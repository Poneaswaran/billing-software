import sys
import os
from datetime import datetime
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, 
    QTableWidgetItem, QLineEdit, QLabel, QPushButton, QComboBox, 
    QDialog, QFormLayout, QCompleter, QHeaderView, QSplitter, 
    QListWidget, QListWidgetItem, QGridLayout, QFrame, QMessageBox, QApplication,
    QSystemTrayIcon, QMenu, QStyle
)
from PyQt6.QtCore import Qt, QStringListModel, QTimer, QEvent
from PyQt6.QtGui import QAction, QKeySequence, QFont, QIcon

from app.models import ProductModel, CustomerModel, BillModel, SettingsModel
from app.utils.helpers import generate_bill_number, convert_unit
from app.printer import PrinterManager
from app.ui_settings import SettingsDialog
from app.ui_reports import ReportsDialog
from app.ui_error_handler import show_error, show_info
from app.ui_products import ManageProductsDialog
from app.ui_preview import BillPreviewDialog
from app.ui_image_preview import ProductImageDialog
from app.ui_search_dropdown import ProductSearchLineEdit
from app.sync import CloudConnectionChecker, DailyCatalogSyncWorker, ToyPopSyncClient

from app.ui_customers import ManageCustomersDialog, CustomerDialog

class DebtCustomersDialog(QDialog):
    """Dialog to show customers with pending debt"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Debt Customers")
        self.resize(700, 500)
        self.init_ui()
        self.load_debt_customers()

    def init_ui(self):
        layout = QVBoxLayout()
        
        # Title
        title = QLabel("💰 Customers with Pending Debt")
        title.setStyleSheet("font-size: 16px; font-weight: bold; padding: 10px;")
        layout.addWidget(title)
        
        # Summary
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet("padding: 5px; color: #e74c3c; font-weight: bold;")
        layout.addWidget(self.summary_label)
        
        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Customer", "Phone", "Bills", "Total Debt", "Action"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 120)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self.show_customer_bills)
        layout.addWidget(self.table)
        
        # Info label
        info_label = QLabel("Double-click a customer to view their debt bills")
        info_label.setStyleSheet("color: #8892a0; font-style: italic;")
        layout.addWidget(info_label)
        
        # Buttons
        btn_layout = QHBoxLayout()
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self.load_debt_customers)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        btn_layout.addWidget(btn_refresh)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)

    def load_debt_customers(self):
        self.table.setRowCount(0)
        debt_data = BillModel.get_debt_by_customer()
        
        total_debt = sum(d['total_debt'] for d in debt_data)
        self.summary_label.setText(f"Total Outstanding: ₹{total_debt:.2f} from {len(debt_data)} customer(s)")
        
        for row, data in enumerate(debt_data):
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(data['customer_name']))
            self.table.setItem(row, 1, QTableWidgetItem(data['customer_phone'] or '-'))
            self.table.setItem(row, 2, QTableWidgetItem(str(data['bill_count'])))
            
            debt_item = QTableWidgetItem(f"₹{data['total_debt']:.2f}")
            debt_item.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, 3, debt_item)
            
            # Store customer_id in first column
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, data['customer_id'])
            
            # View button
            btn_view = QPushButton("View Bills")
            btn_view.clicked.connect(lambda checked, cid=data['customer_id'], name=data['customer_name']: 
                                    self.show_customer_bills_by_id(cid, name))
            self.table.setCellWidget(row, 4, btn_view)

    def show_customer_bills(self, row, col):
        customer_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        customer_name = self.table.item(row, 0).text()
        self.show_customer_bills_by_id(customer_id, customer_name)

    def show_customer_bills_by_id(self, customer_id, customer_name):
        dialog = CustomerDebtBillsDialog(self, customer_id, customer_name)
        dialog.exec()
        self.load_debt_customers()  # Refresh after closing


class CustomerDebtBillsDialog(QDialog):
    """Dialog to show debt bills for a specific customer"""
    def __init__(self, parent, customer_id, customer_name):
        super().__init__(parent)
        self.customer_id = customer_id
        self.setWindowTitle(f"Debt Bills - {customer_name}")
        self.resize(600, 400)
        self.init_ui()
        self.load_bills()

    def init_ui(self):
        layout = QVBoxLayout()
        
        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Bill No.", "Date", "Amount", "Status", "Action"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 100)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table)
        
        # Total
        self.total_label = QLabel("")
        self.total_label.setStyleSheet("font-weight: bold; font-size: 14px; padding: 10px;")
        layout.addWidget(self.total_label)
        
        # Buttons
        btn_layout = QHBoxLayout()
        btn_pay_all = QPushButton("Mark All as Paid")
        btn_pay_all.setStyleSheet("background-color: #4CAF50; color: white;")
        btn_pay_all.clicked.connect(self.mark_all_paid)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        btn_layout.addWidget(btn_pay_all)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)

    def load_bills(self):
        self.table.setRowCount(0)
        bills = BillModel.get_customer_debt_bills(self.customer_id)
        
        total = sum(b['grand_total'] for b in bills)
        self.total_label.setText(f"Total Pending: ₹{total:.2f}")
        
        for row, bill in enumerate(bills):
            self.table.insertRow(row)
            
            bill_item = QTableWidgetItem(bill['bill_number'])
            bill_item.setData(Qt.ItemDataRole.UserRole, bill['id'])
            self.table.setItem(row, 0, bill_item)
            
            self.table.setItem(row, 1, QTableWidgetItem(bill['date_time']))
            self.table.setItem(row, 2, QTableWidgetItem(f"₹{bill['grand_total']:.2f}"))
            
            status_item = QTableWidgetItem("UNPAID")
            status_item.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, 3, status_item)
            
            # Pay button
            btn_pay = QPushButton("Pay")
            btn_pay.setStyleSheet("background-color: #2196F3; color: white;")
            btn_pay.clicked.connect(lambda checked, bid=bill['id']: self.mark_paid(bid))
            self.table.setCellWidget(row, 4, btn_pay)

    def mark_paid(self, bill_id):
        reply = QMessageBox.question(self, "Confirm Payment",
                                    "Mark this bill as paid?",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            if BillModel.mark_bill_as_paid(bill_id):
                self.load_bills()
            else:
                QMessageBox.warning(self, "Error", "Failed to update bill status")

    def mark_all_paid(self):
        reply = QMessageBox.question(self, "Confirm Payment",
                                    "Mark ALL bills as paid for this customer?",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            bills = BillModel.get_customer_debt_bills(self.customer_id)
            BillModel.mark_bills_as_paid([bill['id'] for bill in bills])
            self.load_bills()


class PaymentDialog(QDialog):
    def __init__(self, parent=None, total=0.0):
        super().__init__(parent)
        self.main_window = parent
        self.setWindowTitle("Payment")
        self.total = total
        self.payment_method = "Cash"
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout()
        
        lbl_total = QLabel(f"Total to Pay: ₹{self.total:.2f}")
        lbl_total.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(lbl_total)

        self.method = QComboBox()
        self.method.addItems(["Cash", "UPI", "Card", "Debt"])
        layout.addWidget(self.method)

        btn_pay = QPushButton("Complete Payment")
        btn_pay.clicked.connect(self.complete_payment)
        layout.addWidget(btn_pay)
        
        self.setLayout(layout)

    def complete_payment(self):
        self.payment_method = self.method.currentText()
        
        if self.payment_method == "Debt":
            if not self.main_window.current_customer:
                reply = QMessageBox.question(self, "Customer Required", 
                                           "Debt payment requires a registered customer. Do you want to add one now?",
                                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
                
                if reply == QMessageBox.StandardButton.Yes:
                    dlg = CustomerDialog(self)
                    if dlg.exec():
                        # Update MainWindow with new customer
                        self.main_window.current_customer = {'id': dlg.customer_id, 'name': dlg.customer_name, 'phone': dlg.customer_phone}
                        self.main_window.lbl_cust.setText(f"{dlg.customer_name}")
                        self.main_window.load_customers()
                        self.accept()
                    else:
                        return # User cancelled customer creation
                else:
                    return # User refused to add customer
            else:
                self.accept()
        else:
            self.accept()

from app.ui_dashboard import DashboardWidget

class HeldBillsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Held Bills")
        self.resize(600, 400)
        self.selected_bill = None
        self.init_ui()
        self.load_bills()

    def init_ui(self):
        layout = QVBoxLayout()
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Bill No", "Customer", "Time", "Amount"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self.resume_bill)
        layout.addWidget(self.table)

        btn_resume = QPushButton("Resume Selected")
        btn_resume.clicked.connect(self.resume_bill)
        layout.addWidget(btn_resume)
        
        self.setLayout(layout)

    def load_bills(self):
        self.bills = BillModel.get_held_bills()
        self.table.setRowCount(len(self.bills))
        for row, bill in enumerate(self.bills):
            self.table.setItem(row, 0, QTableWidgetItem(bill['bill_number']))
            self.table.setItem(row, 1, QTableWidgetItem(bill['customer_name'] or "Walk-in"))
            self.table.setItem(row, 2, QTableWidgetItem(bill['date_time']))
            self.table.setItem(row, 3, QTableWidgetItem(f"₹{bill['grand_total']:.2f}"))
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, bill['id'])

    def resume_bill(self):
        row = self.table.currentRow()
        if row >= 0:
            bill_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.selected_bill = next((b for b in self.bills if b['id'] == bill_id), None)
            self.accept()

class RecentBillActionDialog(QDialog):
    """Modal dialog opened when clicking a recent bill: provides Preview Bill, Add More Items, and Close."""
    def __init__(self, parent, bill_data, items):
        super().__init__(parent)
        self.bill_data = bill_data
        self.items = items or []
        self.action_selected = None  # 'preview', 'add_items', or None
        self.setWindowTitle(f"Recent Bill - {bill_data.get('bill_number', 'N/A')}")
        self.resize(540, 520)
        self.setModal(True)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header Details Card
        card = QFrame()
        card.setObjectName("recentBillCard")
        card.setStyleSheet("""
            QFrame#recentBillCard {
                border: 1px solid rgba(127, 143, 166, 0.4);
                border-radius: 8px;
                padding: 10px;
            }
        """)
        card_layout = QGridLayout(card)
        card_layout.setHorizontalSpacing(14)
        card_layout.setVerticalSpacing(8)

        title_lbl = QLabel(f"🧾 Bill: {self.bill_data.get('bill_number', 'N/A')}")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #0097e6;")
        card_layout.addWidget(title_lbl, 0, 0, 1, 2)

        cust_name = self.bill_data.get('customer_name') or 'Walk-in Customer'
        cust_phone = self.bill_data.get('customer_phone') or ''
        cust_str = f"{cust_name} ({cust_phone})" if cust_phone else cust_name

        lbl_cust_key = QLabel("Customer:")
        lbl_cust_key.setStyleSheet("font-weight: bold;")
        lbl_cust_val = QLabel(cust_str)
        card_layout.addWidget(lbl_cust_key, 1, 0)
        card_layout.addWidget(lbl_cust_val, 1, 1)

        lbl_dt_key = QLabel("Date / Time:")
        lbl_dt_key.setStyleSheet("font-weight: bold;")
        lbl_dt_val = QLabel(str(self.bill_data.get('date_time', '')))
        card_layout.addWidget(lbl_dt_key, 2, 0)
        card_layout.addWidget(lbl_dt_val, 2, 1)

        lbl_pay_key = QLabel("Payment:")
        lbl_pay_key.setStyleSheet("font-weight: bold;")
        lbl_pay_val = QLabel(str(self.bill_data.get('payment_method', 'Cash')))
        card_layout.addWidget(lbl_pay_key, 3, 0)
        card_layout.addWidget(lbl_pay_val, 3, 1)

        lbl_tot_key = QLabel("Grand Total:")
        lbl_tot_key.setStyleSheet("font-weight: bold;")
        lbl_tot_val = QLabel(f"₹{self.bill_data.get('grand_total', 0.0):.2f}")
        lbl_tot_val.setStyleSheet("font-size: 16px; font-weight: bold; color: #27ae60;")
        card_layout.addWidget(lbl_tot_key, 4, 0)
        card_layout.addWidget(lbl_tot_val, 4, 1)

        layout.addWidget(card)

        # Items Table
        lbl_items = QLabel(f"📦 Bill Items ({len(self.items)})")
        lbl_items.setStyleSheet("font-weight: bold; font-size: 13px;")
        layout.addWidget(lbl_items)

        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Product", "Qty", "Price", "Total"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setRowCount(len(self.items))

        for row, item in enumerate(self.items):
            self.table.setItem(row, 0, QTableWidgetItem(str(item.get('product_name', ''))))
            self.table.setItem(row, 1, QTableWidgetItem(f"{item.get('quantity', 0)} {item.get('unit', '')}"))
            self.table.setItem(row, 2, QTableWidgetItem(f"₹{item.get('price', 0.0):.2f}"))
            self.table.setItem(row, 3, QTableWidgetItem(f"₹{item.get('total', 0.0):.2f}"))

        layout.addWidget(self.table)

        # Discount & Subtotal info if applicable
        disc_amt = float(self.bill_data.get('discount_amount', 0.0) or 0.0)
        if disc_amt > 0:
            lbl_disc_info = QLabel(f"Subtotal: ₹{self.bill_data.get('subtotal', 0.0):.2f}   |   Discount: -₹{disc_amt:.2f}")
            lbl_disc_info.setAlignment(Qt.AlignmentFlag.AlignRight)
            lbl_disc_info.setStyleSheet("color: #e67e22; font-weight: bold; font-size: 12px;")
            layout.addWidget(lbl_disc_info)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        btn_close = QPushButton("✕ Close")
        btn_close.setMinimumHeight(40)
        btn_close.clicked.connect(self.reject)

        btn_preview = QPushButton("👁 Preview Bill")
        btn_preview.setObjectName("btnPreview")
        btn_preview.setMinimumHeight(40)
        btn_preview.clicked.connect(self.preview_bill)

        btn_add_items = QPushButton("➕ Add More Items")
        btn_add_items.setObjectName("primaryBtn")
        btn_add_items.setMinimumHeight(40)
        btn_add_items.clicked.connect(self.add_more_items)

        btn_layout.addWidget(btn_close)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_preview)
        btn_layout.addWidget(btn_add_items)

        layout.addLayout(btn_layout)

    def preview_bill(self):
        parent = self.parent()
        printer_mgr = getattr(parent, 'printer_manager', None)
        preview_dlg = BillPreviewDialog(self, self.bill_data, self.items, printer_mgr)
        preview_dlg.exec()

    def add_more_items(self):
        self.action_selected = 'add_items'
        self.accept()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.update_window_title()
        self.resize(1200, 800)
        self.printer_manager = PrinterManager()
        self.cart = []
        self.current_customer = None
        self.editing_bill_id = None
        self.editing_bill_number = None
        self.toypop_connected = False
        self.conn_checker = None
        self.daily_sync_worker = None
        self._bills_sync_worker = None
        self._manual_sync_worker = None
        self._cloud_action_worker = None
        self._processing_bill = False
        self.force_quit = False
        self.minimize_to_tray_on_close = SettingsModel.get_setting('minimize_to_tray', 'true').lower() == 'true'
        self.tray_icon = None
        self.single_instance_server = None
        self._notified_tray_minimize = False
        self.init_ui()
        self.init_tray_icon()
        self.load_products()
        self.load_customers()
        self.load_recent_bills()
        self.check_toypop_connection()
        QTimer.singleShot(200, self.prod_search.setFocus)
        QTimer.singleShot(1500, self.queue_manual_item_sync)

        # Keyboard Shortcuts
        self.shortcut_f1 = QAction("Focus Search", self)
        self.shortcut_f1.setShortcut("F1")
        self.shortcut_f1.triggered.connect(self.focus_search)
        self.addAction(self.shortcut_f1)

        self.shortcut_f2 = QAction("Focus Qty", self)
        self.shortcut_f2.setShortcut("F2")
        self.shortcut_f2.triggered.connect(self.qty_input.setFocus)
        self.addAction(self.shortcut_f2)

        self.shortcut_f3 = QAction("Focus Discount", self)
        self.shortcut_f3.setShortcut("F3")
        self.shortcut_f3.triggered.connect(self.focus_discount)
        self.addAction(self.shortcut_f3)

    def init_ui(self):
        from PyQt6.QtWidgets import QTabWidget
        
        # ... (menu code)
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        
        settings_action = QAction("Settings", self)
        settings_action.triggered.connect(self.open_settings)
        file_menu.addAction(settings_action)

        reports_action = QAction("Reports", self)
        reports_action.triggered.connect(self.open_reports)
        file_menu.addAction(reports_action)
        
        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.force_quit_app)
        file_menu.addAction(exit_action)

        # ToyPop Cloud Sync Menu
        cloud_menu = menubar.addMenu("☁️ ToyPop Cloud")
        
        sync_all_action = QAction("Sync All Now (F5)", self)
        sync_all_action.setShortcut("F5")
        sync_all_action.triggered.connect(self.trigger_full_cloud_sync)
        cloud_menu.addAction(sync_all_action)
        
        sync_cat_action = QAction("Download Products Catalog", self)
        sync_cat_action.triggered.connect(self.trigger_catalog_sync)
        cloud_menu.addAction(sync_cat_action)
        
        upload_bills_action = QAction("Upload Pending Offline Bills", self)
        upload_bills_action.triggered.connect(self.trigger_bills_sync)
        cloud_menu.addAction(upload_bills_action)
        
        cloud_menu.addSeparator()
        test_cloud_action = QAction("Test Connection", self)
        test_cloud_action.triggered.connect(self.test_cloud_handshake)
        cloud_menu.addAction(test_cloud_action)

        # Tabs
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        # Tab 1: Billing
        self.billing_tab = QWidget()
        self.init_billing_tab()
        self.tabs.addTab(self.billing_tab, "Billing")

        # Tab 2: Dashboard
        self.dashboard_tab = DashboardWidget()
        self.tabs.addTab(self.dashboard_tab, "Dashboard")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Status Bar with Cloud Connection Badge
        status_bar = self.statusBar()
        self.status_cloud_lbl = QLabel("⚪ ToyPop: Checking...")
        self.status_cloud_lbl.setObjectName("statusCloudLbl")
        self.update_cloud_status_style(False)
        status_bar.addPermanentWidget(self.status_cloud_lbl)

    def update_cloud_status_style(self, connected: bool, store_name: str = ""):
        if not hasattr(self, 'status_cloud_lbl'):
            return
        from app.models import SettingsModel
        theme = SettingsModel.get_setting('theme', 'Light')
        is_dark = (theme == 'Dark')
        if connected:
            color = "#4cd137" if is_dark else "#2e7d32"
            text = f"🟢 ToyPop: Connected ({store_name})" if store_name else "🟢 ToyPop: Connected"
        else:
            color = "#8892a0" if is_dark else "#777777"
            text = "⚪ ToyPop: Offline"
        self.status_cloud_lbl.setText(text)
        self.status_cloud_lbl.setStyleSheet(f"padding: 2px 10px; font-weight: bold; color: {color}; font-size: 11px;")

    def update_window_title(self):
        from app.models import SettingsModel
        store_name = SettingsModel.get_setting('store_name', 'ToyPop Chennai')
        if not store_name:
            store_name = 'ToyPop Chennai'
        title = f"{store_name} Billing" if "billing" not in store_name.lower() else store_name
        self.setWindowTitle(title)

    def init_billing_tab(self):
        main_layout = QHBoxLayout(self.billing_tab)
        main_layout.setSpacing(20)
        main_layout.setContentsMargins(20, 20, 20, 20)

        # Left Side: Billing
        billing_layout = QVBoxLayout()
        billing_layout.setSpacing(15)
        
        # Customer Section
        cust_group = QWidget()
        cust_layout = QHBoxLayout(cust_group)
        cust_layout.setContentsMargins(0, 0, 0, 0)
        
        self.cust_search = QLineEdit()
        self.cust_search.setPlaceholderText("🔍 Search Customer (Name/Phone)... [F1]")
        self._cust_completer_model = QStringListModel([])
        self._cust_suggestion_map = {}
        self.cust_completer = QCompleter(self._cust_completer_model, self)
        self.cust_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.cust_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.cust_completer.activated.connect(self.on_customer_select)
        self.cust_search.setCompleter(self.cust_completer)
        self._cust_search_timer = QTimer(self)
        self._cust_search_timer.setSingleShot(True)
        self._cust_search_timer.setInterval(150)
        self._cust_search_timer.timeout.connect(self._refresh_customer_completer)
        self.cust_search.textEdited.connect(self._on_cust_search_edited)
        self.cust_search.returnPressed.connect(self.search_customer)
        btn_add_cust = QPushButton("+ New")
        btn_add_cust.setToolTip("Add New Customer")
        btn_add_cust.clicked.connect(self.add_customer)
        self.lbl_cust = QLabel("Walk-in Customer")
        self.lbl_cust.setObjectName("lblCust")
        
        cust_layout.addWidget(self.cust_search, 2)
        cust_layout.addWidget(btn_add_cust)
        cust_layout.addWidget(self.lbl_cust, 1)
        billing_layout.addWidget(cust_group)

        # Product Search
        prod_group = QWidget()
        prod_layout = QHBoxLayout(prod_group)
        prod_layout.setContentsMargins(0, 0, 0, 0)

        self.prod_search = ProductSearchLineEdit(self)
        self.prod_search.product_selected.connect(self.on_product_dropdown_selected)
        self.prod_search.returnPressed.connect(self.add_product_to_cart_manual)
        
        self.qty_input = QLineEdit("1")
        self.qty_input.setPlaceholderText("Qty [F2]")
        self.qty_input.setFixedWidth(60)
        self.qty_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qty_input.returnPressed.connect(self.add_product_to_cart_manual)
        
        btn_add_prod = QPushButton("Add Item")
        btn_add_prod.clicked.connect(self.add_product_to_cart_manual)

        prod_layout.addWidget(self.prod_search, 4)
        prod_layout.addWidget(self.qty_input)
        prod_layout.addWidget(btn_add_prod)
        billing_layout.addWidget(prod_group)

        # Editing Bill Notification Banner (Shown when adding items to recent bill)
        self.banner_editing = QFrame()
        self.banner_editing.setObjectName("editingBanner")
        self.banner_editing.setStyleSheet("""
            QFrame#editingBanner {
                background-color: #fef3c7;
                border: 1.5px solid #f59e0b;
                border-radius: 8px;
                padding: 6px 12px;
            }
            QLabel#editingInfo {
                color: #92400e;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton#btnCancelEdit {
                background-color: #ef4444;
                color: #ffffff;
                font-size: 12px;
                font-weight: bold;
                border-radius: 4px;
                padding: 4px 10px;
                border: none;
            }
            QPushButton#btnCancelEdit:hover {
                background-color: #dc2626;
            }
        """)
        banner_layout = QHBoxLayout(self.banner_editing)
        banner_layout.setContentsMargins(6, 4, 6, 4)
        
        self.lbl_editing_info = QLabel("")
        self.lbl_editing_info.setObjectName("editingInfo")
        btn_cancel_edit = QPushButton("✕ Cancel Edit")
        btn_cancel_edit.setObjectName("btnCancelEdit")
        btn_cancel_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel_edit.clicked.connect(self.cancel_bill_edit)
        
        banner_layout.addWidget(self.lbl_editing_info)
        banner_layout.addStretch()
        banner_layout.addWidget(btn_cancel_edit)
        
        self.banner_editing.setVisible(False)
        billing_layout.addWidget(self.banner_editing)

        # Cart Table
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["Product", "Qty", "Unit", "Price", "Discount", "Total", "Action"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 65)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.cellChanged.connect(self.on_cart_item_changed)
        self.table.itemClicked.connect(self.on_cart_item_clicked)
        self.table.itemDoubleClicked.connect(self.on_cart_item_double_clicked)
        billing_layout.addWidget(self.table)

        # Totals
        totals_frame = QFrame()
        totals_frame.setObjectName("totalsFrame")
        totals_layout = QFormLayout(totals_frame)
        totals_layout.setContentsMargins(20, 20, 20, 20)
        
        self.lbl_subtotal = QLabel("0.00")
        self.lbl_subtotal.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lbl_tax = QLabel("0.00")
        self.lbl_tax.setAlignment(Qt.AlignmentFlag.AlignRight)
        
        # Discount input with Number (₹) or Percentage (%) selector
        discount_box = QHBoxLayout()
        discount_box.setContentsMargins(0, 0, 0, 0)
        discount_box.setSpacing(6)

        self.discount_input = QLineEdit("0")
        self.discount_input.setPlaceholderText("0 [F3]")
        self.discount_input.setFixedWidth(70)
        self.discount_input.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.discount_input.textChanged.connect(self.recalculate_totals)

        self.discount_type = QComboBox()
        self.discount_type.addItems(["%", "₹"])
        self.discount_type.setFixedWidth(54)
        self.discount_type.setToolTip("Discount Mode: Percentage (%) or Amount in Rupees (₹)")
        self.discount_type.currentIndexChanged.connect(self.recalculate_totals)

        discount_box.addStretch()
        discount_box.addWidget(self.discount_input)
        discount_box.addWidget(self.discount_type)
        
        self.lbl_discount_amt = QLabel("0.00")
        self.lbl_discount_amt.setAlignment(Qt.AlignmentFlag.AlignRight)
        
        self.lbl_grand_total = QLabel("₹0.00")
        self.lbl_grand_total.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lbl_grand_total.setObjectName("lblGrandTotal")
        
        totals_layout.addRow("Subtotal:", self.lbl_subtotal)
        totals_layout.addRow("Tax:", self.lbl_tax)
        totals_layout.addRow("Discount:", discount_box)
        totals_layout.addRow("Discount Amt:", self.lbl_discount_amt)
        totals_layout.addRow("Grand Total:", self.lbl_grand_total)
        billing_layout.addWidget(totals_frame)

        # Actions
        actions_layout = QHBoxLayout()
        btn_hold = QPushButton("Hold Bill")
        btn_hold.setObjectName("holdBtn")
        btn_hold.setMinimumHeight(50)
        btn_hold.clicked.connect(self.hold_bill)

        btn_clear = QPushButton("Clear Bill")
        btn_clear.setObjectName("dangerBtn")
        btn_clear.setMinimumHeight(50)
        btn_clear.clicked.connect(self.clear_cart)
        
        self.btn_print = QPushButton("Complete & Print (F12)")
        self.btn_print.setObjectName("primaryBtn")
        self.btn_print.setMinimumHeight(50)
        self.btn_print.clicked.connect(self.process_bill)
        
        actions_layout.addWidget(btn_hold)
        actions_layout.addWidget(btn_clear)
        actions_layout.addWidget(self.btn_print, 2)
        billing_layout.addLayout(actions_layout)

        # Right Side: Sidebar (Recent Bills & Quick Products)
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setSpacing(15)
        
        # Resume Bill Button
        self.btn_resume = QPushButton("📄 Resume Held Bill")
        self.btn_resume.setObjectName("resumeBtn")
        self.btn_resume.clicked.connect(self.resume_held_bill)
        sidebar_layout.addWidget(self.btn_resume)

        # Recent Bills
        recent_header_layout = QHBoxLayout()
        lbl_recent = QLabel("🕒 Recent Bills")
        lbl_recent.setObjectName("sectionHeader")
        
        btn_clear_history = QPushButton("Clear")
        btn_clear_history.setFixedWidth(60)
        btn_clear_history.setToolTip("Clear All Bill History")
        btn_clear_history.clicked.connect(self.clear_bill_history)
        
        recent_header_layout.addWidget(lbl_recent)
        recent_header_layout.addStretch()
        recent_header_layout.addWidget(btn_clear_history)
        
        sidebar_layout.addLayout(recent_header_layout)
        
        self.recent_list = QListWidget()
        self.recent_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recent_list.itemClicked.connect(self.on_recent_bill_clicked)
        sidebar_layout.addWidget(self.recent_list)
        
        # Product Management
        btn_manage_prod = QPushButton("🛠 Manage Products")
        btn_manage_prod.clicked.connect(self.open_product_dialog)
        sidebar_layout.addWidget(btn_manage_prod)

        # Debt Customers
        btn_debt = QPushButton("💰 Debt Customers")
        btn_debt.setObjectName("debtBtn")
        btn_debt.clicked.connect(self.show_debt_customers)
        sidebar_layout.addWidget(btn_debt)

        # Settings
        btn_settings = QPushButton("⚙ Settings")
        btn_settings.clicked.connect(self.open_settings)
        sidebar_layout.addWidget(btn_settings)

        # Combine Layouts
        splitter = QSplitter(Qt.Orientation.Horizontal)
        left_widget = QWidget()
        left_widget.setLayout(billing_layout)
        right_widget = QWidget()
        right_widget.setLayout(sidebar_layout)
        
        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        
        main_layout.addWidget(splitter)

        # Shortcuts
        QAction("Print", self, shortcut=QKeySequence("F12"), triggered=self.process_bill)

    def focus_search(self):
        self.cust_search.setFocus()
        self.cust_search.selectAll()

    def focus_discount(self):
        self.discount_input.setFocus()
        self.discount_input.selectAll()

    def hold_bill(self):
        if not self.cart:
            show_error(self, "Empty Cart", "Cannot hold an empty bill.")
            return

        grand_total = float(self.lbl_grand_total.text().replace('₹', ''))
        bill_data = {
            'bill_number': generate_bill_number(),
            'customer_id': self.current_customer['id'] if self.current_customer else None,
            'subtotal': float(self.lbl_subtotal.text().replace('₹', '')),
            'grand_total': grand_total,
            'discount_amount': float(self.lbl_discount_amt.text().replace('₹', '')),
            'date_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
        try:
            BillModel.hold_bill(bill_data, self.cart)
            show_info(self, "Bill Held", "Bill has been put on hold.")
            self.clear_cart()
        except Exception as e:
            show_error(self, "Error", f"Failed to hold bill: {e}")

    def resume_held_bill(self):
        dlg = HeldBillsDialog(self)
        if dlg.exec() and dlg.selected_bill:
            bill = dlg.selected_bill
            
            # Load Customer
            if bill['customer_id']:
                # Would be better to fetch customer details, but for now we might have them in result if we joined
                # Re-fetching just to be safe or simple assignment if name/phone is enough
                self.current_customer = {
                    'id': bill['customer_id'],
                    'name': bill.get('customer_name', 'Unknown'),
                    'phone': bill.get('customer_phone', '')
                }
                self.lbl_cust.setText(f"{self.current_customer['name']} ({self.current_customer['phone']})")
                self.cust_search.clear()
            else:
                self.current_customer = None
                self.lbl_cust.setText("Walk-in Customer")
                
            # Load Items
            items = BillModel.get_bill_items(bill['id'])
            self.cart = items
            self.discount_type.setCurrentIndex(1)
            self.discount_input.setText(str(max(0, (bill.get('discount_amount') or 0) - sum(it.get('discount_amount', 0) for it in items))))
            
            # Delete the held bill to avoid dupes logic (as per plan)
            BillModel.delete_bill(bill['id'])
            
            self.update_cart_table()
            show_info(self, "Resumed", "Bill resumed successfully.")

    def _index_product(self, p):
        if not hasattr(self, '_prod_by_id'):
            self._prod_by_id = {}
            self._prod_by_code = {}
            self._prod_by_name = {}
        self._prod_by_id[p['id']] = p
        code = str(p.get('code') or '').strip().lower()
        if code:
            self._prod_by_code[code] = p
        for alias in p.get('aliases', []):
            al = str(alias or '').strip().lower()
            if al:
                self._prod_by_code[al] = p
        name = str(p.get('name') or '').strip().lower()
        if name and name not in self._prod_by_name:
            self._prod_by_name[name] = p

    def load_products(self):
        self.products = ProductModel.get_all_products()
        self._prod_by_id = {}
        self._prod_by_code = {}
        self._prod_by_name = {}
        for p in self.products:
            self._index_product(p)
        if hasattr(self, 'prod_search'):
            self.prod_search.set_products(self.products)

    def load_customers(self):
        # Scalable lazy customer lookup: never load 20,000+ customers into memory/completer upfront.
        self.customers = []
        if hasattr(self, '_cust_suggestion_map'):
            self._cust_suggestion_map.clear()
        if hasattr(self, '_cust_completer_model'):
            self._cust_completer_model.setStringList([])

    def _on_cust_search_edited(self, text):
        if len(text.strip()) < 2:
            if hasattr(self, '_cust_completer_model'):
                self._cust_completer_model.setStringList([])
            return
        self._cust_search_timer.start()

    def _refresh_customer_completer(self):
        query = self.cust_search.text().strip()
        if len(query) < 2:
            return
        matches = CustomerModel.search_customer(query, limit=25)
        self._cust_suggestion_map = {}
        names = []
        for c in matches:
            label = f"{c['name']} ({c['phone']})"
            self._cust_suggestion_map[label] = c
            names.append(label)
        self._cust_completer_model.setStringList(names)
        if names and self.cust_search.hasFocus():
            self.cust_completer.complete()

    def load_recent_bills(self):
        self.recent_list.clear()
        bills = BillModel.get_recent_bills()
        for b in bills:
            item = QListWidgetItem(f"{b['bill_number']} - ₹{b['grand_total']:.2f}")
            item.setData(Qt.ItemDataRole.UserRole, b)
            item.setToolTip("Click to view: Preview Bill, Add More Items, or Close")
            self.recent_list.addItem(item)

    def on_recent_bill_clicked(self, item):
        bill_data = item.data(Qt.ItemDataRole.UserRole)
        if not bill_data:
            txt = item.text()
            bnum = txt.split(' - ')[0].strip()
            bill_data = BillModel.get_bill_by_number(bnum)
            if not bill_data:
                return

        items = BillModel.get_bill_items(bill_data['id'])
        dlg = RecentBillActionDialog(self, bill_data, items)
        if dlg.exec() and dlg.action_selected == 'add_items':
            self.load_bill_for_adding_items(bill_data, items)

    def load_bill_for_adding_items(self, bill_data, items):
        if self.cart:
            reply = QMessageBox.question(
                self,
                "Cart Not Empty",
                f"The cart currently has {len(self.cart)} item(s).\n\nDo you want to discard the active cart and load items from bill {bill_data['bill_number']} to add more items?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.editing_bill_id = bill_data['id']
        self.editing_bill_number = bill_data['bill_number']

        # Load Customer
        if bill_data.get('customer_id'):
            cust = CustomerModel.get_customer_by_id(bill_data['customer_id'])
            if cust:
                self.current_customer = cust
            else:
                self.current_customer = {
                    'id': bill_data['customer_id'],
                    'name': bill_data.get('customer_name') or 'Customer',
                    'phone': bill_data.get('customer_phone') or ''
                }
            self.lbl_cust.setText(f"{self.current_customer['name']} ({self.current_customer['phone']})")
        else:
            self.current_customer = None
            self.lbl_cust.setText("Walk-in Customer")

        # Load items into active cart (shallow-copy items)
        self.cart = [dict(it) for it in items]

        # Load discount
        disc_amt = max(0, float(bill_data.get('discount_amount', 0.0) or 0.0) - sum(it.get('discount_amount', 0) for it in self.cart))
        if disc_amt > 0:
            self.discount_type.setCurrentText("₹")
            self.discount_input.setText(f"{disc_amt:.2f}".rstrip('0').rstrip('.'))
        else:
            self.discount_input.setText("0")

        # Show editing banner & update button
        self.banner_editing.setVisible(True)
        self.lbl_editing_info.setText(f"✏ Editing Bill: {bill_data['bill_number']} — Add more items, then click Update Bill to finish.")
        self.btn_print.setText(f"Update Bill ({bill_data['bill_number']}) [F12]")

        self.update_cart_table()
        self.prod_search.setFocus()

    def cancel_bill_edit(self):
        reply = QMessageBox.question(
            self,
            "Cancel Editing",
            "Stop adding items to this bill and clear the cart?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.clear_cart()

    def search_customer(self):
        query = self.cust_search.text().strip()
        if not query:
            return
        customers = CustomerModel.search_customer(query, limit=1)
        if customers:
            c = customers[0]
            self.current_customer = c
            self.lbl_cust.setText(f"{c['name']} ({c['phone']})")
            self.cust_search.clear()
            self.prod_search.setFocus()
        else:
            show_info(self, "Not Found", "Customer not found.")

    def on_customer_select(self, text):
        c = getattr(self, '_cust_suggestion_map', {}).get(text)
        if not c and '(' in text and text.endswith(')'):
            phone = text.split('(')[-1][:-1].strip()
            c = CustomerModel.get_customer_by_phone(phone)
        if c:
            self.current_customer = c
            self.lbl_cust.setText(f"{c['name']} ({c['phone']})")
            self.cust_search.clear()
            self.prod_search.setFocus()

    def add_customer(self):
        dlg = ManageCustomersDialog(self)
        if dlg.exec():
            if dlg.selected_customer:
                self.current_customer = dlg.selected_customer
                self.lbl_cust.setText(f"{self.current_customer['name']} ({self.current_customer['phone']})")
            self.load_customers()

    def on_product_dropdown_selected(self, product):
        """Called when a product is clicked/selected in the search dropdown popup."""
        if not product:
            return
        self.add_to_cart(product)
        self.qty_input.setText("1")
        self.prod_search.clear()
        self.prod_search.setFocus()

    def keyPressEvent(self, event):
        # If user presses printable character while on billing tab and not in an input,
        # redirect to product search (scanner auto-focus)
        if hasattr(self, 'tabs') and self.tabs.currentIndex() == 0 and hasattr(self, 'prod_search'):
            auto_focus = SettingsModel.get_setting('scanner_auto_focus', 'true').lower() == 'true'
            if auto_focus:
                text = event.text()
                if text and text.isprintable() and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
                    self.prod_search.setFocus()
                    self.prod_search.setText(self.prod_search.text() + text)
                    return
        super().keyPressEvent(event)

    def add_product_to_cart_manual(self):
        text = self.prod_search.text().strip()
        if not text:
            return

        # Strip optional scanner prefix if configured in settings
        try:
            prefix = SettingsModel.get_setting('scanner_prefix', '')
            if prefix and text.startswith(prefix):
                text = text[len(prefix):].strip()
        except Exception:
            pass

        # 1. First check ProductModel for exact code, barcode, or alias match in DB
        try:
            p_match = ProductModel.get_product_by_code_or_alias(text)
            if p_match:
                self.add_to_cart(p_match)
                self.prod_search.clear()
                self.qty_input.setText("1")
                self.prod_search.setFocus()
                return
        except Exception:
            pass

        # 2. O(1) exact match in indexed lookup maps (code, barcode, aliases, or name)
        t_lower = text.lower()
        by_code = getattr(self, '_prod_by_code', None)
        by_name = getattr(self, '_prod_by_name', None)
        if isinstance(by_code, dict) and isinstance(by_name, dict):
            exact = by_code.get(t_lower) or by_name.get(t_lower)
            if exact:
                self.add_to_cart(exact)
                self.prod_search.clear()
                self.qty_input.setText("1")
                self.prod_search.setFocus()
                return

        # 3. Fallback: partial match in loaded products list (only checks if not found via O(1) exact)
        for p in self.products:
            p_code = str(p.get('code', '')).lower()
            p_name = str(p.get('name', '')).lower()
            if t_lower in p_name or t_lower in p_code:
                self.add_to_cart(p)
                self.prod_search.clear()
                self.qty_input.setText("1")
                self.prod_search.setFocus()
                return

        # Unknown name: add immediately, with no product-details dialog.
        try:
            product = ProductModel.add_manual_product(text)
            self.add_to_cart(product)
            if isinstance(self.products, list) and not any(x.get('id') == product.get('id') for x in self.products):
                self.products.append(product)
                if isinstance(by_code, dict):
                    self._index_product(product)
                if hasattr(self, 'prod_search') and hasattr(self.prod_search, 'popup'):
                    self.prod_search.popup.add_product(product)
            self.prod_search.clear()
            self.qty_input.setText("1")
            self.prod_search.setFocus()
            self.queue_manual_item_sync()
        except Exception as exc:
            show_error(self, "Unable to add item", str(exc))

    def _on_tab_changed(self, index):
        if index == 1 and hasattr(self, 'dashboard_tab'):
            self.dashboard_tab.load_data()

    def queue_manual_item_sync(self):
        from app.sync import SyncWorker
        if not hasattr(self, '_manual_sync_timer'):
            self._manual_sync_timer = QTimer(self)
            self._manual_sync_timer.setInterval(60000)
            self._manual_sync_timer.timeout.connect(self.queue_manual_item_sync)
            self._manual_sync_timer.start()
        if getattr(self, '_manual_sync_worker', None) and self._manual_sync_worker.isRunning():
            return
        self._manual_sync_worker = SyncWorker(mode="manual", parent=self)
        self._manual_sync_worker.start()

    def queue_bills_sync(self):
        """Triggers non-blocking background upload of pending bills (one worker at a time)."""
        from app.sync import SyncWorker
        if getattr(self, '_bills_sync_worker', None) and self._bills_sync_worker.isRunning():
            return
        worker = SyncWorker(mode="bills", parent=self)
        worker.finished.connect(self._on_background_bills_sync_finished)
        self._bills_sync_worker = worker
        worker.start()

    def _on_background_bills_sync_finished(self, res: dict):
        synced = res.get("synced_bills", 0)
        pending = res.get("pending") or 0
        if synced > 0 and hasattr(self, 'statusBar'):
            self.statusBar().showMessage(f"☁️ Synced {synced} bill(s) to ToyPop Cloud", 4000)
        if pending > 0 and not res.get("offline") and not getattr(self, 'force_quit', False):
            QTimer.singleShot(500, self.queue_bills_sync)

    def on_cart_item_clicked(self, item):
        pass

    def on_cart_item_double_clicked(self, item):
        """Opens high-resolution image dialog when double-clicking a cart item."""
        row = item.row()
        if row < len(self.cart):
            cart_item = self.cart[row]
            prod_id = cart_item.get('product_id')
            by_id = getattr(self, '_prod_by_id', None)
            p = by_id.get(prod_id) if isinstance(by_id, dict) else next((x for x in self.products if x['id'] == prod_id), None)
            if p and p.get('image_url') and self.toypop_connected:
                from app.ui_image_preview import ProductImageDialog
                from app.image_loader import ImageLoader
                loader = ImageLoader.get_instance()
                pix = loader.load_image(p['image_url'])
                dlg = ProductImageDialog(self, p, pix)
                dlg.exec()

    def check_toypop_connection(self):
        """Asynchronously checks if ToyPop Cloud is connected."""
        try:
            self.conn_checker = CloudConnectionChecker(parent=self)
            self.conn_checker.status_checked.connect(self.on_cloud_status_updated)
            self.conn_checker.start()
        except Exception:
            self.on_cloud_status_updated(False, {})

    def on_cloud_status_updated(self, connected: bool, data: dict):
        self.toypop_connected = connected
        if hasattr(self, 'prod_search'):
            self.prod_search.set_toypop_connected(connected)
        store_name = data.get("store", {}).get("name", "ToyPop Cloud") if connected else ""
        self.update_cloud_status_style(connected, store_name)
        if connected:
            self.trigger_daily_or_first_time_sync()

    def trigger_daily_or_first_time_sync(self):
        """Automatically downloads catalog on first time setup or performs daily sync when cloud connected."""
        try:
            self.daily_sync_worker = DailyCatalogSyncWorker(parent=self)
            self.daily_sync_worker.sync_started.connect(self.on_daily_sync_started)
            self.daily_sync_worker.sync_completed.connect(self.on_daily_sync_completed)
            self.daily_sync_worker.start()
        except Exception as e:
            print(f"[Sync] Daily sync trigger note: {e}")

    def on_daily_sync_started(self, message: str):
        self.statusBar().showMessage(f"☁️ {message}", 6000)

    def on_daily_sync_completed(self, success: bool, res: dict):
        if success:
            self.load_products()
            is_first = res.get("is_first_time", False)
            upserted = res.get("upserted", res.get("synced", 0))
            removed = res.get("removed", 0)
            if is_first:
                msg = f"✓ Initial setup complete: {upserted} products downloaded from ToyPop Cloud!"
            else:
                msg = f"✓ Daily catalog update complete: {upserted} synced, {removed} removed"
            self.statusBar().showMessage(msg, 6000)

    def init_tray_icon(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self.tray_icon = QSystemTrayIcon(self)
        
        # Load icon
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        icon_path = os.path.join(base_dir, "assets", "icon.ico")
        if os.path.exists(icon_path):
            icon = QIcon(icon_path)
        else:
            icon = self.windowIcon()
            if icon.isNull():
                icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
                
        self.tray_icon.setIcon(icon)
        self.tray_icon.setToolTip("ToyPop POS & Billing (Ready - Instant Launch)")
        
        tray_menu = QMenu()
        open_act = QAction("🏪 Open Billing Screen", self)
        open_act.triggered.connect(self.show_and_activate)
        tray_menu.addAction(open_act)
        
        sync_act = QAction("☁️ Sync Cloud Catalog", self)
        sync_act.triggered.connect(self.trigger_full_cloud_sync)
        tray_menu.addAction(sync_act)
        
        settings_act = QAction("⚙️ Settings", self)
        settings_act.triggered.connect(self.open_settings)
        tray_menu.addAction(settings_act)
        
        tray_menu.addSeparator()
        exit_act = QAction("❌ Exit ToyPop Billing", self)
        exit_act.triggered.connect(self.force_quit_app)
        tray_menu.addAction(exit_act)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        
        show_tray = SettingsModel.get_setting('show_tray_icon', 'true').lower() == 'true'
        if show_tray:
            self.tray_icon.show()

    def on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_and_activate()

    def show_and_activate(self):
        from app.single_instance import force_activate_window
        force_activate_window(self)

    def force_quit_app(self):
        self.force_quit = True
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        if not getattr(self, 'force_quit', False) and getattr(self, 'minimize_to_tray_on_close', True):
            event.ignore()
            self.hide()
            if not getattr(self, '_notified_tray_minimize', False):
                if hasattr(self, 'tray_icon') and self.tray_icon and self.tray_icon.isVisible():
                    self.tray_icon.showMessage(
                        "ToyPop Billing",
                        "Application minimized to background. Click desktop shortcut or tray icon to open instantly!",
                        QSystemTrayIcon.MessageIcon.Information,
                        2500
                    )
                    self._notified_tray_minimize = True
            return

        # Full shutdown cleanup
        if hasattr(self, 'tray_icon') and self.tray_icon:
            self.tray_icon.hide()
        if hasattr(self, 'single_instance_server') and self.single_instance_server:
            self.single_instance_server.close()
        if hasattr(self, 'conn_checker') and self.conn_checker and self.conn_checker.isRunning():
            self.conn_checker.wait(1000)
        if hasattr(self, 'daily_sync_worker') and self.daily_sync_worker and self.daily_sync_worker.isRunning():
            self.daily_sync_worker.wait(1000)
        if getattr(self, '_manual_sync_worker', None) and self._manual_sync_worker.isRunning():
            self._manual_sync_worker.wait(1500)
        if getattr(self, '_bills_sync_worker', None) and self._bills_sync_worker.isRunning():
            self._bills_sync_worker.wait(1500)
        if getattr(self, '_cloud_action_worker', None) and self._cloud_action_worker.isRunning():
            self._cloud_action_worker.wait(1500)
        super().closeEvent(event)

    def add_to_cart(self, product):
        try:
            qty = float(self.qty_input.text())
        except ValueError:
            qty = 1.0
        
        # Check if product already exists in cart
        for item in self.cart:
            if item['product_id'] == product['id']:
                item['quantity'] += qty
                item['total'] = item['quantity'] * item['price']
                self.update_cart_table()
                return

        total = qty * product['price_per_unit']
        
        self.cart.append({
            'product_id': product['id'],
            'product_name': product['name'],
            'quantity': qty,
            'unit': product['base_unit'],
            'price': product['price_per_unit'],
            'total': total
        })
        self.update_cart_table()

    def update_cart_table(self):
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        subtotal = 0
        line_discounts = 0
        try:
            self.table.setRowCount(len(self.cart))
            for row, item in enumerate(self.cart):
                gross = round(item['quantity'] * item['price'], 2)
                item['discount_amount'] = min(max(0, item.get('discount_amount', 0)), max(0, gross))
                item['total'] = round(gross - item['discount_amount'], 2)
                line_discounts += item['discount_amount']
                # Product Name (Read-only)
                name_item = QTableWidgetItem(item['product_name'])
                name_item.setFlags(name_item.flags() ^ Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, 0, name_item)
                
                # Qty (Editable)
                self.table.setItem(row, 1, QTableWidgetItem(str(item['quantity'])))
                
                # Unit (Editable - ideally ComboBox but text for now)
                self.table.setItem(row, 2, QTableWidgetItem(item['unit']))
                
                # Price (Editable)
                self.table.setItem(row, 3, QTableWidgetItem(f"{item['price']:.2f}"))
                
                self.table.setItem(row, 4, QTableWidgetItem(f"{item['discount_amount']:.2f}"))
                self.table.item(row, 4).setToolTip("Row discount in rupees or a percentage such as 10%")
                # Total (Read-only)
                total_item = QTableWidgetItem(f"₹{item['total']:.2f}")
                total_item.setFlags(total_item.flags() ^ Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, 5, total_item)

                # Delete Action Button with Trash Icon
                btn_del = QPushButton()
                btn_del.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
                btn_del.setToolTip(f"Remove {item['product_name']} from cart")
                btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_del.setFixedSize(32, 28)
                btn_del.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(231, 76, 60, 0.15);
                        border: 1px solid #e74c3c;
                        border-radius: 4px;
                        padding: 2px;
                    }
                    QPushButton:hover {
                        background-color: #e74c3c;
                    }
                    QPushButton:pressed {
                        background-color: #c0392b;
                    }
                """)
                btn_del.clicked.connect(lambda _, it=item: self.remove_cart_item(it))

                container = QWidget()
                cell_layout = QHBoxLayout(container)
                cell_layout.setContentsMargins(0, 0, 0, 0)
                cell_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cell_layout.addWidget(btn_del)
                self.table.setCellWidget(row, 6, container)
                
                subtotal += gross
        finally:
            self.table.setUpdatesEnabled(True)
            self.table.blockSignals(False)

        self._update_totals_labels(subtotal, line_discounts)

    def recalculate_totals(self):
        """Recalculates totals without rebuilding cart table row widgets."""
        subtotal = 0.0
        line_discounts = 0.0
        for item in self.cart:
            gross = round(item['quantity'] * item['price'], 2)
            disc = min(max(0, item.get('discount_amount', 0)), max(0, gross))
            subtotal += gross
            line_discounts += disc
        self._update_totals_labels(subtotal, line_discounts)

    def _update_totals_labels(self, subtotal, line_discounts):
        self.lbl_subtotal.setText(f"₹{subtotal:.2f}")
        
        # Calculate Discount (Percentage or Fixed Number in Rupees)
        raw_text = self.discount_input.text().strip() if hasattr(self, 'discount_input') else "0"
        if raw_text.endswith('%'):
            if hasattr(self, 'discount_type') and self.discount_type.currentText() != '%':
                self.discount_type.blockSignals(True)
                self.discount_type.setCurrentText('%')
                self.discount_type.blockSignals(False)
            raw_text = raw_text[:-1].strip()
        elif raw_text.startswith('₹') or raw_text.lower().startswith('rs'):
            if hasattr(self, 'discount_type') and self.discount_type.currentText() != '₹':
                self.discount_type.blockSignals(True)
                self.discount_type.setCurrentText('₹')
                self.discount_type.blockSignals(False)
            raw_text = raw_text.lstrip('₹rsRS').strip()

        try:
            disc_val = float(raw_text) if raw_text else 0.0
        except ValueError:
            disc_val = 0.0

        if disc_val < 0:
            disc_val = 0.0

        mode = self.discount_type.currentText() if hasattr(self, 'discount_type') else "%"
        if mode == "%":
            disc_val = min(disc_val, 100.0)
            discount_amount = ((subtotal - line_discounts) * disc_val) / 100.0
        else:
            discount_amount = min(disc_val, subtotal - line_discounts)

        discount_amount = round(discount_amount + line_discounts, 2)
        self.lbl_discount_amt.setText(f"₹{discount_amount:.2f}")
        
        grand_total = max(0.0, subtotal - discount_amount)
        self.lbl_grand_total.setText(f"₹{grand_total:.2f}")

    def on_cart_item_changed(self, row, column):
        try:
            item = self.cart[row]
            if column == 1: # Qty
                item['quantity'] = float(self.table.item(row, column).text())
            elif column == 2: # Unit
                item['unit'] = self.table.item(row, column).text()
            elif column == 3: # Price
                # Remove currency symbol if present
                text = self.table.item(row, column).text().replace('₹', '')
                item['price'] = float(text)
            
            elif column == 4:
                from decimal import Decimal, InvalidOperation
                text = self.table.item(row, column).text().strip()
                try:
                    value = Decimal(text.rstrip('%'))
                except InvalidOperation:
                    raise ValueError("Invalid discount")
                if not value.is_finite() or value < 0:
                    raise ValueError("Invalid discount")
                gross = Decimal(str(item['quantity'])) * Decimal(str(item['price']))
                item['discount_amount'] = round(float(gross * min(value, 100) / 100 if text.endswith('%') else min(value, gross)), 2)
            # Recalculate total
            item['total'] = item['quantity'] * item['price']
            self.update_cart_table()
        except ValueError:
            pass # Ignore invalid input

    def remove_cart_item(self, item_to_remove):
        """Removes a specific product from the active billing cart."""
        if item_to_remove in self.cart:
            self.cart.remove(item_to_remove)
            self.update_cart_table()
            self.prod_search.setFocus()

    def clear_cart(self):
        self.cart = []
        self.current_customer = None
        self.lbl_cust.setText("Walk-in Customer")
        self.editing_bill_id = None
        self.editing_bill_number = None
        if hasattr(self, 'banner_editing'):
            self.banner_editing.setVisible(False)
        if hasattr(self, 'btn_print'):
            self.btn_print.setText("Complete & Print (F12)")
        if hasattr(self, 'discount_input'):
            self.discount_input.setText("0")
        self.update_cart_table()

    def process_bill(self):
        if getattr(self, '_processing_bill', False):
            return
        if not self.cart:
            show_error(self, "Empty Cart", "Add items to cart first.")
            return

        self._processing_bill = True
        try:
            grand_total = float(self.lbl_grand_total.text().replace('₹', ''))
            dlg = PaymentDialog(self, grand_total)
            if dlg.exec():
                is_updating = bool(getattr(self, 'editing_bill_id', None))
                bill_number = self.editing_bill_number if is_updating else generate_bill_number()

                bill_data = {
                    'bill_number': bill_number,
                    'customer_id': self.current_customer['id'] if self.current_customer else None,
                    'subtotal': float(self.lbl_subtotal.text().replace('₹', '')),
                    'grand_total': grand_total,
                    'discount_amount': float(self.lbl_discount_amt.text().replace('₹', '')),
                    'payment_method': dlg.payment_method,
                    'customer_name': self.current_customer['name'] if self.current_customer else "Walk-in Customer",
                    'customer_phone': self.current_customer['phone'] if self.current_customer else "",
                    'date_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }
                
                try:
                    # Save to DB (update existing bill or create new bill)
                    if is_updating:
                        BillModel.update_bill(self.editing_bill_id, bill_data, self.cart)
                        updated = BillModel.get_bill_by_id(self.editing_bill_id)
                        if updated:
                            bill_data['date_time'] = updated['date_time']
                        self.editing_bill_id = None
                        self.editing_bill_number = None
                        if hasattr(self, 'banner_editing'):
                            self.banner_editing.setVisible(False)
                        if hasattr(self, 'btn_print'):
                            self.btn_print.setText("Complete & Print (F12)")
                    else:
                        BillModel.create_bill(bill_data, self.cart)
                    
                    # Show Preview & Print
                    preview_dlg = BillPreviewDialog(self, bill_data, self.cart, self.printer_manager)
                    preview_dlg.exec()

                    self.clear_cart()
                    self.load_recent_bills()

                    # Trigger non-blocking background cloud sync (never freezes UI)
                    self.queue_bills_sync()
                except Exception as e:
                    show_error(self, "Error", f"Failed to process bill: {e}")
        finally:
            self._processing_bill = False

    def open_settings(self):
        dlg = SettingsDialog(self)
        if dlg.exec():
            # Reload Title & Theme
            self.update_window_title()
            from app.models import SettingsModel
            from app.ui_styles import apply_theme_to_app
            theme = SettingsModel.get_setting('theme', 'Light')
            touch_mode = SettingsModel.get_setting('touch_mode', 'false').lower() == 'true'
            apply_theme_to_app(QApplication.instance(), theme, touch_mode)
            if hasattr(self, 'prod_search'):
                self.prod_search.apply_theme(theme)
            self.update_cloud_status_style(self.toypop_connected)

    def show_debt_customers(self):
        """Show dialog with customers who have pending debt"""
        dlg = DebtCustomersDialog(self)
        dlg.exec()

    def clear_bill_history(self):
        reply = QMessageBox.question(self, "Confirm Delete", 
                                   "Are you sure you want to delete ALL bill history? This cannot be undone.",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            BillModel.delete_all_bills()
            self.load_recent_bills()
            show_info(self, "Success", "All bill history cleared.")

    def open_reports(self):
        ReportsDialog(self).exec()

    def open_product_dialog(self):
        ManageProductsDialog(self).exec()
        self.load_products()

    def _start_cloud_action(self, mode, status_msg, on_success, on_error_title):
        from app.sync import SyncWorker
        if getattr(self, '_cloud_action_worker', None) and self._cloud_action_worker.isRunning():
            self.statusBar().showMessage("Cloud sync already in progress...", 3000)
            return
        self.statusBar().showMessage(status_msg)
        worker = SyncWorker(mode=mode, parent=self)
        worker.finished.connect(on_success)
        worker.error.connect(lambda err: self._on_cloud_action_error(on_error_title, err))
        self._cloud_action_worker = worker
        worker.start()

    def _on_cloud_action_error(self, title, err):
        self.statusBar().showMessage(f"✗ {title}", 5000)
        QMessageBox.warning(self, title, str(err))

    def test_cloud_handshake(self):
        self._start_cloud_action(
            "bootstrap",
            "Testing ToyPop Cloud connection...",
            self._on_bootstrap_done,
            "Connection Failed",
        )

    def _on_bootstrap_done(self, res):
        store = res.get("data", {}).get("store", {})
        self.check_toypop_connection()
        QMessageBox.information(
            self,
            "Cloud Connected",
            f"Connected to ToyPop Cloud!\n\nStore: {store.get('name')}\nGSTIN: {store.get('gstin')}\nServer Time: {res.get('data', {}).get('serverTime')}"
        )

    def trigger_catalog_sync(self):
        self._start_cloud_action(
            "catalog",
            "Downloading updated product catalog from ToyPop Cloud...",
            self._on_catalog_sync_done,
            "Sync Error",
        )

    def _on_catalog_sync_done(self, res):
        self.load_products()
        self.check_toypop_connection()
        upserted = res.get('upserted', res.get('synced', 0))
        removed = res.get('removed', 0)
        self.statusBar().showMessage(f"✓ Catalog updated: {upserted} synced, {removed} removed", 5000)
        QMessageBox.information(
            self,
            "Catalog Synced",
            f"Product catalog updated from cloud!\n\nSynced: {upserted}\nRemoved: {removed}"
        )

    def trigger_bills_sync(self):
        self._start_cloud_action(
            "bills_all",
            "Uploading pending bills to ToyPop Cloud...",
            self._on_bills_sync_done,
            "Upload Issue",
        )

    def _on_bills_sync_done(self, res):
        synced = res.get("synced_bills", 0)
        pending = res.get("pending", 0)
        self.statusBar().showMessage(f"✓ Uploaded {synced} bills to cloud", 5000)
        QMessageBox.information(
            self,
            "Bills Synchronized",
            f"Offline retail bills uploaded to cloud!\n\nUploaded: {synced}\nRemaining: {pending}"
        )

    def trigger_full_cloud_sync(self):
        self._start_cloud_action(
            "full",
            "Performing full ToyPop Cloud synchronization...",
            self._on_full_sync_done,
            "Sync Warning",
        )

    def _on_full_sync_done(self, res):
        self.load_products()
        cat = res.get("catalog", {})
        bills = res.get("bills", {})
        upserted = cat.get('upserted', cat.get('synced', 0))
        removed = cat.get('removed', 0)
        uploaded = bills.get('synced_bills', 0)
        self.statusBar().showMessage(f"✓ Full sync completed: {upserted} prods synced, {uploaded} bills uploaded", 6000)
        QMessageBox.information(
            self,
            "Sync Complete",
            f"Full synchronization completed!\n\nCatalog: {upserted} synced, {removed} removed\nBills Uploaded: {uploaded}"
        )
