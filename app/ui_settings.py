from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPushButton, 
    QComboBox, QTabWidget, QWidget, QLabel, QHBoxLayout, QSpinBox,
    QCheckBox, QGroupBox, QMessageBox, QApplication
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
import os
from app.models import SettingsModel
from app.printer import PrinterManager
from app.utils.autostart import is_autostart_enabled, set_autostart_enabled
import serial.tools.list_ports

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(500, 400)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout()
        self.tabs = QTabWidget()

        # Store Settings
        self.store_tab = QWidget()
        self.store_layout = QFormLayout()
        self.store_name = QLineEdit(SettingsModel.get_setting('store_name', 'ToyPop Chennai'))
        self.store_address = QLineEdit(SettingsModel.get_setting('store_address', ''))
        self.store_phone = QLineEdit(SettingsModel.get_setting('store_phone', ''))
        self.store_website = QLineEdit(SettingsModel.get_setting('store_website', ''))
        self.store_website.setPlaceholderText("e.g. www.toypop.in")
        
        self.header_message = QLineEdit(SettingsModel.get_setting('header_message', ''))
        self.header_message.setPlaceholderText("Message on top of receipt")
        
        # Logo
        logo_row = QHBoxLayout()
        self.logo_path = QLineEdit(SettingsModel.get_setting('shop_logo_path', ''))
        self.logo_path.setPlaceholderText("Path to logo image...")
        self.logo_path.textChanged.connect(self.update_logo_preview)
        btn_browse_logo = QPushButton("Browse")
        btn_browse_logo.clicked.connect(self.browse_logo)
        logo_row.addWidget(self.logo_path)
        logo_row.addWidget(btn_browse_logo)

        self.logo_preview_lbl = QLabel()
        self.logo_preview_lbl.setStyleSheet("border: 1px dashed #bbb; padding: 4px; background: #fff; max-height: 80px;")
        self.logo_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.update_logo_preview(self.logo_path.text())

        self.store_layout.addRow("Store Name:", self.store_name)
        self.store_layout.addRow("Address:", self.store_address)
        self.store_layout.addRow("Phone:", self.store_phone)
        self.store_layout.addRow("Website:", self.store_website)
        self.store_layout.addRow("Header Msg:", self.header_message)
        self.store_layout.addRow("Logo:", logo_row)
        self.store_layout.addRow("", self.logo_preview_lbl)
        
        self.store_tab.setLayout(self.store_layout)
        self.tabs.addTab(self.store_tab, "Store Info")

        # Printer Settings
        self.printer_tab = QWidget()
        self.printer_layout = QVBoxLayout()
        
        # Printer Type Selection
        type_group = QGroupBox("Printer Type")
        type_layout = QFormLayout()
        
        self.printer_type = QComboBox()
        self.printer_type.addItems(["Windows Printer", "USB (Direct)", "Serial", "Network", "Dummy"])
        self.printer_type.setCurrentText(SettingsModel.get_setting('printer_type', 'Windows Printer'))
        self.printer_type.currentTextChanged.connect(self.on_printer_type_changed)
        type_layout.addRow("Type:", self.printer_type)
        type_group.setLayout(type_layout)
        self.printer_layout.addWidget(type_group)
        
        # Windows Printer Selection
        self.windows_printer_group = QGroupBox("Windows Printer")
        win_layout = QFormLayout()
        
        win_printer_row = QHBoxLayout()
        self.windows_printer_combo = QComboBox()
        self.windows_printer_combo.setMinimumWidth(250)
        self.refresh_windows_printers()
        self.windows_printer_combo.setCurrentText(SettingsModel.get_setting('windows_printer_name', ''))
        win_printer_row.addWidget(self.windows_printer_combo)
        
        btn_refresh_win = QPushButton("Refresh")
        btn_refresh_win.clicked.connect(self.refresh_windows_printers)
        win_printer_row.addWidget(btn_refresh_win)
        win_layout.addRow("Printer:", win_printer_row)
        
        self.windows_printer_group.setLayout(win_layout)
        self.printer_layout.addWidget(self.windows_printer_group)
        
        # USB Printer Settings
        self.usb_group = QGroupBox("USB Printer (Direct ESC/POS)")
        usb_layout = QFormLayout()
        
        # USB Printer Detection
        usb_detect_row = QHBoxLayout()
        self.usb_printer_combo = QComboBox()
        self.usb_printer_combo.setMinimumWidth(250)
        self.usb_printer_combo.currentIndexChanged.connect(self.on_usb_printer_selected)
        usb_detect_row.addWidget(self.usb_printer_combo)
        
        btn_detect_usb = QPushButton("Detect")
        btn_detect_usb.clicked.connect(self.detect_usb_printers)
        usb_detect_row.addWidget(btn_detect_usb)
        usb_layout.addRow("Detected:", usb_detect_row)
        
        self.printer_vid = QLineEdit(SettingsModel.get_setting('printer_usb_vid', ''))
        self.printer_vid.setPlaceholderText("e.g., 0x0483")
        self.printer_pid = QLineEdit(SettingsModel.get_setting('printer_usb_pid', ''))
        self.printer_pid.setPlaceholderText("e.g., 0x5740")
        usb_layout.addRow("VID (Hex):", self.printer_vid)
        usb_layout.addRow("PID (Hex):", self.printer_pid)
        
        self.usb_group.setLayout(usb_layout)
        self.printer_layout.addWidget(self.usb_group)
        
        # Serial Settings
        self.serial_group = QGroupBox("Serial Port")
        serial_layout = QFormLayout()
        
        serial_row = QHBoxLayout()
        self.printer_port = QComboBox()
        self.printer_port.setEditable(True)
        self.refresh_serial_ports()
        self.printer_port.setCurrentText(SettingsModel.get_setting('printer_serial_port', 'COM1'))
        serial_row.addWidget(self.printer_port)
        
        btn_refresh_serial = QPushButton("Refresh")
        btn_refresh_serial.clicked.connect(self.refresh_serial_ports)
        serial_row.addWidget(btn_refresh_serial)
        serial_layout.addRow("Port:", serial_row)
        
        self.serial_group.setLayout(serial_layout)
        self.printer_layout.addWidget(self.serial_group)
        
        # Network Settings
        self.network_group = QGroupBox("Network Printer")
        network_layout = QFormLayout()
        self.printer_ip = QLineEdit(SettingsModel.get_setting('printer_ip', '192.168.1.100'))
        self.printer_ip.setPlaceholderText("e.g., 192.168.1.100")
        network_layout.addRow("IP Address:", self.printer_ip)
        self.network_group.setLayout(network_layout)
        self.printer_layout.addWidget(self.network_group)
        
        # Paper Size Settings
        paper_group = QGroupBox("Paper Size")
        paper_layout = QFormLayout()
        
        self.paper_size = QComboBox()
        self.paper_size.addItems(["80mm (48 chars)", "58mm (32 chars)", "76mm (42 chars)", "Custom"])
        self.paper_size.setCurrentText(SettingsModel.get_setting('paper_size', '80mm (48 chars)'))
        self.paper_size.currentTextChanged.connect(self.on_paper_size_changed)
        paper_layout.addRow("Paper Width:", self.paper_size)
        
        self.chars_per_line = QSpinBox()
        self.chars_per_line.setRange(20, 80)
        self.chars_per_line.setValue(int(SettingsModel.get_setting('chars_per_line', '48')))
        self.chars_per_line.setSuffix(" characters")
        paper_layout.addRow("Characters/Line:", self.chars_per_line)
        
        self.font_size = QComboBox()
        self.font_size.addItems(["Small", "Normal", "Large"])
        self.font_size.setCurrentText(SettingsModel.get_setting('receipt_font_size', 'Normal'))
        paper_layout.addRow("Font Size:", self.font_size)
        
        self.line_spacing = QComboBox()
        self.line_spacing.addItems(["Compact", "Normal", "Relaxed"])
        self.line_spacing.setCurrentText(SettingsModel.get_setting('line_spacing', 'Normal'))
        paper_layout.addRow("Line Spacing:", self.line_spacing)
        
        paper_group.setLayout(paper_layout)
        self.printer_layout.addWidget(paper_group)
        
        # Initialize paper settings visibility
        self.on_paper_size_changed(self.paper_size.currentText())
        
        # Test Print Button
        btn_test = QPushButton("🖨️ Test Print")
        btn_test.clicked.connect(self.test_print)
        self.printer_layout.addWidget(btn_test)
        
        self.printer_layout.addStretch()
        self.printer_tab.setLayout(self.printer_layout)
        self.tabs.addTab(self.printer_tab, "Printer")
        
        # Initialize visibility
        self.on_printer_type_changed(self.printer_type.currentText())

        # Email Settings
        self.email_tab = QWidget()
        self.email_layout = QFormLayout()
        self.smtp_server = QLineEdit(SettingsModel.get_setting('smtp_server', ''))
        self.smtp_port = QLineEdit(SettingsModel.get_setting('smtp_port', '587'))
        self.smtp_user = QLineEdit(SettingsModel.get_setting('smtp_user', ''))
        self.smtp_pass = QLineEdit(SettingsModel.get_setting('smtp_pass', ''))
        self.smtp_pass.setEchoMode(QLineEdit.EchoMode.Password)
        
        self.email_layout.addRow("SMTP Server:", self.smtp_server)
        self.email_layout.addRow("SMTP Port:", self.smtp_port)
        self.email_layout.addRow("Email User:", self.smtp_user)
        self.email_layout.addRow("Email Pass:", self.smtp_pass)
        self.email_tab.setLayout(self.email_layout)
        self.tabs.addTab(self.email_tab, "Email")

        # Appearance Settings
        self.appearance_tab = QWidget()
        self.appearance_layout = QFormLayout()
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Light", "Dark"])
        self.theme_combo.setCurrentText(SettingsModel.get_setting('theme', 'Light'))
        self.appearance_layout.addRow("Theme:", self.theme_combo)
        
        self.touch_mode = QCheckBox("Enable Touch Screen Mode (Larger UI)")
        self.touch_mode.setChecked(SettingsModel.get_setting('touch_mode', 'false').lower() == 'true')
        self.appearance_layout.addRow(self.touch_mode)
        
        self.appearance_tab.setLayout(self.appearance_layout)
        self.tabs.addTab(self.appearance_tab, "Appearance")

        # Barcode Scanner Settings
        self.scanner_tab = QWidget()
        self.scanner_layout = QVBoxLayout()
        
        # Scanner Type Group
        scanner_type_group = QGroupBox("Scanner Type")
        scanner_type_layout = QFormLayout()
        
        self.scanner_type = QComboBox()
        self.scanner_type.addItems(["USB HID (Keyboard Mode)", "Serial COM Port", "Keyboard Wedge"])
        self.scanner_type.setCurrentText(SettingsModel.get_setting('scanner_type', 'USB HID (Keyboard Mode)'))
        self.scanner_type.currentTextChanged.connect(self.on_scanner_type_changed)
        scanner_type_layout.addRow("Scanner Type:", self.scanner_type)
        
        scanner_type_group.setLayout(scanner_type_layout)
        self.scanner_layout.addWidget(scanner_type_group)
        
        # Serial Port Settings Group
        self.serial_group = QGroupBox("Serial Port Settings")
        serial_layout = QFormLayout()
        
        # COM Port selection with refresh button
        com_port_layout = QHBoxLayout()
        self.scanner_com_port = QComboBox()
        self.scanner_com_port.setMinimumWidth(200)
        self.refresh_com_ports()
        self.scanner_com_port.setCurrentText(SettingsModel.get_setting('scanner_com_port', ''))
        com_port_layout.addWidget(self.scanner_com_port)
        
        self.refresh_ports_btn = QPushButton("Refresh")
        self.refresh_ports_btn.clicked.connect(self.refresh_com_ports)
        com_port_layout.addWidget(self.refresh_ports_btn)
        com_port_layout.addStretch()
        
        serial_layout.addRow("COM Port:", com_port_layout)
        
        self.scanner_baud_rate = QComboBox()
        self.scanner_baud_rate.addItems(["1200", "2400", "4800", "9600", "19200", "38400", "57600", "115200"])
        self.scanner_baud_rate.setCurrentText(SettingsModel.get_setting('scanner_baud_rate', '9600'))
        serial_layout.addRow("Baud Rate:", self.scanner_baud_rate)
        
        self.serial_group.setLayout(serial_layout)
        self.scanner_layout.addWidget(self.serial_group)
        
        # Scanner Behavior Group
        behavior_group = QGroupBox("Scanner Behavior")
        behavior_layout = QFormLayout()
        
        self.scanner_prefix = QLineEdit(SettingsModel.get_setting('scanner_prefix', ''))
        self.scanner_prefix.setPlaceholderText("Characters before barcode (optional)")
        behavior_layout.addRow("Barcode Prefix:", self.scanner_prefix)
        
        self.scanner_suffix = QComboBox()
        self.scanner_suffix.addItems(["Enter (\\r)", "Newline (\\n)", "Tab (\\t)", "None"])
        self.scanner_suffix.setCurrentText(SettingsModel.get_setting('scanner_suffix', 'Enter (\\r)'))
        behavior_layout.addRow("Barcode Suffix:", self.scanner_suffix)
        
        self.scanner_timeout = QSpinBox()
        self.scanner_timeout.setRange(50, 1000)
        self.scanner_timeout.setSuffix(" ms")
        self.scanner_timeout.setValue(int(SettingsModel.get_setting('scanner_timeout', '100')))
        behavior_layout.addRow("Scan Timeout:", self.scanner_timeout)
        
        behavior_group.setLayout(behavior_layout)
        self.scanner_layout.addWidget(behavior_group)
        
        # Options Group
        options_group = QGroupBox("Options")
        options_layout = QVBoxLayout()
        
        self.scanner_auto_focus = QCheckBox("Auto-focus barcode field on scan")
        self.scanner_auto_focus.setChecked(SettingsModel.get_setting('scanner_auto_focus', 'true').lower() == 'true')
        options_layout.addWidget(self.scanner_auto_focus)
        
        self.scanner_beep = QCheckBox("Play sound on successful scan")
        self.scanner_beep.setChecked(SettingsModel.get_setting('scanner_beep', 'true').lower() == 'true')
        options_layout.addWidget(self.scanner_beep)
        
        self.scanner_auto_search = QCheckBox("Auto-search product after scan")
        self.scanner_auto_search.setChecked(SettingsModel.get_setting('scanner_auto_search', 'true').lower() == 'true')
        options_layout.addWidget(self.scanner_auto_search)
        
        options_group.setLayout(options_layout)
        self.scanner_layout.addWidget(options_group)
        
        # Test Scanner Button
        test_layout = QHBoxLayout()
        self.test_scanner_btn = QPushButton("Test Scanner")
        self.test_scanner_btn.clicked.connect(self.test_scanner)
        test_layout.addWidget(self.test_scanner_btn)
        test_layout.addStretch()
        self.scanner_layout.addLayout(test_layout)
        
        self.scanner_layout.addStretch()
        self.scanner_tab.setLayout(self.scanner_layout)
        self.tabs.addTab(self.scanner_tab, "Barcode Scanner")
        
        # Initialize serial group visibility
        self.on_scanner_type_changed(self.scanner_type.currentText())

        # ToyPop Cloud Sync Tab
        self.cloud_tab = QWidget()
        self.cloud_layout = QVBoxLayout()
        
        cloud_config_group = QGroupBox("ToyPop Cloud Credentials")
        cloud_form = QFormLayout()
        
        self.cloud_api_url = QLineEdit(SettingsModel.get_setting('cloud_api_url', 'http://localhost:3000'))
        self.cloud_api_key = QLineEdit(SettingsModel.get_setting('cloud_api_key', 'tppos_live_toypop_pos_terminal_secret_2026'))
        self.cloud_terminal_id = QLineEdit(SettingsModel.get_setting('cloud_terminal_id', 'CHENNAI-POS-01'))
        
        cloud_form.addRow("Server URL:", self.cloud_api_url)
        cloud_form.addRow("POS API Key:", self.cloud_api_key)
        cloud_form.addRow("Terminal ID:", self.cloud_terminal_id)
        cloud_config_group.setLayout(cloud_form)
        self.cloud_layout.addWidget(cloud_config_group)
        
        cloud_actions_group = QGroupBox("Synchronization Controls")
        actions_layout = QVBoxLayout()
        
        self.lbl_cloud_status = QLabel("Ready to sync with ToyPop Cloud.")
        self.lbl_cloud_status.setStyleSheet("font-size: 13px; color: #1c3f2d; font-weight: bold; padding: 6px 0;")
        actions_layout.addWidget(self.lbl_cloud_status)
        
        btn_test_conn = QPushButton("🔗 Test Connection & Store Bootstrap")
        btn_test_conn.clicked.connect(self.test_cloud_connection)
        actions_layout.addWidget(btn_test_conn)
        
        btn_sync_cat = QPushButton("📦 Sync Products Catalog from Cloud")
        btn_sync_cat.clicked.connect(self.sync_cloud_catalog)
        actions_layout.addWidget(btn_sync_cat)
        
        btn_sync_bills = QPushButton("📤 Upload Offline Bills to Cloud")
        btn_sync_bills.clicked.connect(self.sync_offline_bills)
        actions_layout.addWidget(btn_sync_bills)
        
        cloud_actions_group.setLayout(actions_layout)
        self.cloud_layout.addWidget(cloud_actions_group)
        self.cloud_layout.addStretch()
        
        self.cloud_tab.setLayout(self.cloud_layout)
        self.tabs.addTab(self.cloud_tab, "ToyPop Cloud")

        # System & Startup Tab (Background Service & Instant Launch)
        self.system_tab = QWidget()
        self.system_layout = QVBoxLayout()
        
        system_group = QGroupBox("Background Service & Instant Launch")
        sys_inner_layout = QVBoxLayout()
        
        initial_autostart = is_autostart_enabled() or SettingsModel.get_setting('autostart_with_windows', 'true').lower() == 'true'
        self.autostart_checkbox = QCheckBox("Start ToyPop Billing automatically with Windows (Instant Launch mode)")
        self.autostart_checkbox.setChecked(initial_autostart)
        lbl_auto_desc = QLabel("Pre-warms the billing engine in the background when Windows boots.\nWhen you double-click the desktop shortcut, the app opens instantly in under 0.1s.")
        lbl_auto_desc.setStyleSheet("color: #666; font-size: 11px; margin-left: 20px; margin-bottom: 8px;")
        
        self.minimize_to_tray_checkbox = QCheckBox("Minimize to system tray when closing window")
        self.minimize_to_tray_checkbox.setChecked(SettingsModel.get_setting('minimize_to_tray', 'true').lower() == 'true')
        lbl_tray_desc = QLabel("Clicking the [X] button keeps ToyPop Billing ready in memory for instant re-opening throughout the day.\nRight-click tray icon or use File -> Exit to fully quit.")
        lbl_tray_desc.setStyleSheet("color: #666; font-size: 11px; margin-left: 20px; margin-bottom: 8px;")

        self.show_tray_icon_checkbox = QCheckBox("Show System Tray icon in Windows taskbar notification area")
        self.show_tray_icon_checkbox.setChecked(SettingsModel.get_setting('show_tray_icon', 'true').lower() == 'true')
        lbl_icon_desc = QLabel("Displays a convenient tray icon near the clock for quick access and cloud sync.")
        lbl_icon_desc.setStyleSheet("color: #666; font-size: 11px; margin-left: 20px; margin-bottom: 8px;")

        sys_inner_layout.addWidget(self.autostart_checkbox)
        sys_inner_layout.addWidget(lbl_auto_desc)
        sys_inner_layout.addWidget(self.minimize_to_tray_checkbox)
        sys_inner_layout.addWidget(lbl_tray_desc)
        sys_inner_layout.addWidget(self.show_tray_icon_checkbox)
        sys_inner_layout.addWidget(lbl_icon_desc)
        sys_inner_layout.addStretch()
        
        system_group.setLayout(sys_inner_layout)
        self.system_layout.addWidget(system_group)
        self.system_layout.addStretch()
        self.system_tab.setLayout(self.system_layout)
        self.tabs.addTab(self.system_tab, "System & Startup")

        layout.addWidget(self.tabs)

        self.save_btn = QPushButton("Save Settings")
        self.save_btn.clicked.connect(self.save_settings)
        layout.addWidget(self.save_btn)

        self.setLayout(layout)

    def update_logo_preview(self, path):
        """Update logo thumbnail preview"""
        if path and os.path.exists(path):
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                self.logo_preview_lbl.setPixmap(
                    pixmap.scaled(200, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                self.logo_preview_lbl.setVisible(True)
                return
        self.logo_preview_lbl.setText("No logo selected")
        self.logo_preview_lbl.setVisible(bool(path))

    def browse_logo(self):
        from PyQt6.QtWidgets import QFileDialog
        filename, _ = QFileDialog.getOpenFileName(self, "Select Logo", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if filename:
            self.logo_path.setText(filename)
            self.update_logo_preview(filename)

    def save_settings(self):
        SettingsModel.set_setting('store_name', self.store_name.text())
        SettingsModel.set_setting('store_address', self.store_address.text())
        SettingsModel.set_setting('store_phone', self.store_phone.text())
        SettingsModel.set_setting('store_website', self.store_website.text().strip())
        SettingsModel.set_setting('header_message', self.header_message.text())
        SettingsModel.set_setting('shop_logo_path', self.logo_path.text())
        
        SettingsModel.set_setting('printer_type', self.printer_type.currentText())
        SettingsModel.set_setting('windows_printer_name', self.windows_printer_combo.currentText())
        SettingsModel.set_setting('printer_usb_vid', self.printer_vid.text())
        SettingsModel.set_setting('printer_usb_pid', self.printer_pid.text())
        SettingsModel.set_setting('printer_serial_port', self.printer_port.currentText())
        SettingsModel.set_setting('printer_ip', self.printer_ip.text())
        
        # Save Paper Size settings
        SettingsModel.set_setting('paper_size', self.paper_size.currentText())
        SettingsModel.set_setting('chars_per_line', str(self.chars_per_line.value()))
        SettingsModel.set_setting('receipt_font_size', self.font_size.currentText())
        SettingsModel.set_setting('line_spacing', self.line_spacing.currentText())

        SettingsModel.set_setting('smtp_server', self.smtp_server.text())
        SettingsModel.set_setting('smtp_port', self.smtp_port.text())
        SettingsModel.set_setting('smtp_user', self.smtp_user.text())
        SettingsModel.set_setting('smtp_pass', self.smtp_pass.text())
        
        SettingsModel.set_setting('theme', self.theme_combo.currentText())
        SettingsModel.set_setting('touch_mode', str(self.touch_mode.isChecked()).lower())

        # Save Barcode Scanner settings
        SettingsModel.set_setting('scanner_type', self.scanner_type.currentText())
        SettingsModel.set_setting('scanner_com_port', self.scanner_com_port.currentText())
        SettingsModel.set_setting('scanner_baud_rate', self.scanner_baud_rate.currentText())
        SettingsModel.set_setting('scanner_prefix', self.scanner_prefix.text())
        SettingsModel.set_setting('scanner_suffix', self.scanner_suffix.currentText())
        SettingsModel.set_setting('scanner_timeout', str(self.scanner_timeout.value()))
        SettingsModel.set_setting('scanner_auto_focus', str(self.scanner_auto_focus.isChecked()).lower())
        SettingsModel.set_setting('scanner_beep', str(self.scanner_beep.isChecked()).lower())
        SettingsModel.set_setting('scanner_auto_search', str(self.scanner_auto_search.isChecked()).lower())

        # Save ToyPop Cloud settings
        SettingsModel.set_setting('cloud_api_url', self.cloud_api_url.text().strip())
        SettingsModel.set_setting('cloud_api_key', self.cloud_api_key.text().strip())
        SettingsModel.set_setting('cloud_terminal_id', self.cloud_terminal_id.text().strip())

        # Save System & Startup settings
        is_auto = self.autostart_checkbox.isChecked()
        is_min_tray = self.minimize_to_tray_checkbox.isChecked()
        is_show_tray = self.show_tray_icon_checkbox.isChecked()

        SettingsModel.set_setting('autostart_with_windows', str(is_auto).lower())
        SettingsModel.set_setting('minimize_to_tray', str(is_min_tray).lower())
        SettingsModel.set_setting('show_tray_icon', str(is_show_tray).lower())

        set_autostart_enabled(is_auto)

        parent = self.parent()
        if parent:
            if hasattr(parent, 'minimize_to_tray_on_close'):
                parent.minimize_to_tray_on_close = is_min_tray
            if hasattr(parent, 'tray_icon') and parent.tray_icon:
                parent.tray_icon.setVisible(is_show_tray)

        self.accept()

    def test_cloud_connection(self):
        from app.sync import ToyPopSyncClient
        client = ToyPopSyncClient(
            base_url=self.cloud_api_url.text().strip(),
            api_key=self.cloud_api_key.text().strip(),
            terminal_id=self.cloud_terminal_id.text().strip()
        )
        self.lbl_cloud_status.setText("Testing connection to ToyPop Cloud...")
        QApplication.processEvents()
        res = client.bootstrap()
        if res.get("success"):
            store = res["data"].get("store", {})
            self.lbl_cloud_status.setText(f"✓ Connected to {store.get('name', 'ToyPop Cloud')}!")
            QMessageBox.information(
                self,
                "Cloud Connected",
                f"Successfully connected to ToyPop Cloud!\n\nStore: {store.get('name')}\nGSTIN: {store.get('gstin')}\nTerminal: {self.cloud_terminal_id.text().strip()}"
            )
        else:
            err = res.get("error", "Unknown error")
            self.lbl_cloud_status.setText("✗ Connection failed")
            QMessageBox.warning(self, "Connection Error", f"Could not connect to ToyPop Cloud:\n{err}")

    def sync_cloud_catalog(self):
        from app.sync import ToyPopSyncClient
        client = ToyPopSyncClient(
            base_url=self.cloud_api_url.text().strip(),
            api_key=self.cloud_api_key.text().strip(),
            terminal_id=self.cloud_terminal_id.text().strip()
        )
        self.lbl_cloud_status.setText("Syncing catalog with ToyPop Cloud...")
        QApplication.processEvents()
        res = client.sync_catalog(limit=250)
        if res.get("success"):
            upserted = res.get('upserted', res.get('synced', 0))
            removed = res.get('removed', 0)
            self.lbl_cloud_status.setText(f"✓ Synced {upserted} products ({removed} removed)!")
            QMessageBox.information(
                self,
                "Catalog Synced",
                f"Successfully downloaded product catalog!\n\nSynced: {upserted}\nRemoved: {removed}"
            )
        else:
            self.lbl_cloud_status.setText("✗ Catalog sync failed")
            QMessageBox.warning(self, "Catalog Sync Error", f"Catalog sync failed:\n{res.get('error')}")

    def sync_offline_bills(self):
        from app.sync import ToyPopSyncClient
        client = ToyPopSyncClient(
            base_url=self.cloud_api_url.text().strip(),
            api_key=self.cloud_api_key.text().strip(),
            terminal_id=self.cloud_terminal_id.text().strip()
        )
        self.lbl_cloud_status.setText("Uploading offline bills to ToyPop Cloud...")
        QApplication.processEvents()
        res = client.sync_pending_bills()
        if res.get("success"):
            synced = res.get("synced_bills", 0)
            self.lbl_cloud_status.setText(f"✓ Uploaded {synced} bills to cloud!")
            QMessageBox.information(
                self,
                "Bills Synced",
                f"Offline retail bills successfully synchronized!\n\nUploaded Bills: {synced}\nRemaining Pending: {res.get('pending', 0)}"
            )
        else:
            self.lbl_cloud_status.setText("✗ Bill upload encountered errors")
            errs = "\n".join(res.get("errors", ["Unknown error"]))
            QMessageBox.warning(self, "Bill Sync Issues", f"Some bills failed to sync:\n{errs}")

    def on_scanner_type_changed(self, scanner_type):
        """Enable/disable serial settings based on scanner type"""
        is_serial = scanner_type == "Serial COM Port"
        self.serial_group.setEnabled(is_serial)
    
    def on_paper_size_changed(self, paper_size):
        """Update characters per line based on paper size selection"""
        paper_chars = {
            "80mm (48 chars)": 48,
            "58mm (32 chars)": 32,
            "76mm (42 chars)": 42,
        }
        if paper_size in paper_chars:
            self.chars_per_line.setValue(paper_chars[paper_size])
            self.chars_per_line.setEnabled(False)
        else:  # Custom
            self.chars_per_line.setEnabled(True)
    
    def refresh_com_ports(self):
        """Refresh the list of available COM ports"""
        self.scanner_com_port.clear()
        try:
            ports = serial.tools.list_ports.comports()
            for port in ports:
                self.scanner_com_port.addItem(f"{port.device} - {port.description}", port.device)
            if not ports:
                self.scanner_com_port.addItem("No COM ports found")
        except Exception:
            self.scanner_com_port.addItem("Could not detect COM ports")
    
    def test_scanner(self):
        """Open a dialog to test the barcode scanner"""
        test_dialog = QDialog(self)
        test_dialog.setWindowTitle("Test Barcode Scanner")
        test_dialog.resize(400, 150)
        
        layout = QVBoxLayout()
        
        label = QLabel("Scan a barcode to test the scanner:")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        
        test_input = QLineEdit()
        test_input.setPlaceholderText("Scanned barcode will appear here...")
        test_input.setStyleSheet("font-size: 16px; padding: 10px;")
        layout.addWidget(test_input)
        
        result_label = QLabel("")
        result_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(result_label)
        
        def on_scan():
            if test_input.text():
                result_label.setText(f"✓ Scanner working! Scanned: {test_input.text()}")
                result_label.setStyleSheet("color: green; font-weight: bold;")
        
        test_input.returnPressed.connect(on_scan)
        
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(test_dialog.accept)
        layout.addWidget(close_btn)
        
        test_dialog.setLayout(layout)
        test_input.setFocus()
        test_dialog.exec()

    # Printer Settings Methods
    def on_printer_type_changed(self, printer_type):
        """Show/hide printer settings based on type"""
        self.windows_printer_group.setVisible(printer_type == "Windows Printer")
        self.usb_group.setVisible(printer_type == "USB (Direct)")
        self.serial_group.setVisible(printer_type == "Serial")
        self.network_group.setVisible(printer_type == "Network")
    
    def refresh_windows_printers(self):
        """Refresh list of Windows printers"""
        self.windows_printer_combo.clear()
        from app.printer import get_windows_printers
        printers = get_windows_printers()
        if printers:
            self.windows_printer_combo.addItems(printers)
        else:
            self.windows_printer_combo.addItem("No printers found")
    
    def detect_usb_printers(self):
        """Detect USB printers"""
        self.usb_printer_combo.clear()
        from app.printer import get_usb_printers
        
        try:
            printers = get_usb_printers()
            if printers:
                for p in printers:
                    label = f"{p['name']} ({p['vid']}:{p['pid']})"
                    if p.get('is_printer'):
                        label = "🖨️ " + label
                    self.usb_printer_combo.addItem(label, p)
                QMessageBox.information(self, "USB Detection", f"Found {len(printers)} USB device(s)")
            else:
                self.usb_printer_combo.addItem("No USB devices found")
                QMessageBox.warning(self, "USB Detection", 
                    "No USB devices found.\n\n"
                    "Make sure:\n"
                    "1. Your printer is connected and powered on\n"
                    "2. libusb is installed (download from libusb.info)\n\n"
                    "Alternatively, use 'Windows Printer' type instead.")
        except Exception as e:
            self.usb_printer_combo.addItem("Detection failed - use Windows Printer")
            QMessageBox.warning(self, "USB Detection Error", 
                f"Could not detect USB devices: {e}\n\n"
                "Try using 'Windows Printer' type instead - it should show your POS80.")
    
    def on_usb_printer_selected(self, index):
        """Fill VID/PID when USB printer is selected"""
        data = self.usb_printer_combo.currentData()
        if data:
            self.printer_vid.setText(data['vid'])
            self.printer_pid.setText(data['pid'])
    
    def refresh_serial_ports(self):
        """Refresh serial ports for printer"""
        self.printer_port.clear()
        try:
            ports = serial.tools.list_ports.comports()
            for port in ports:
                self.printer_port.addItem(f"{port.device}", port.device)
            if not ports:
                self.printer_port.addItem("COM1")
        except Exception:
            self.printer_port.addItems(["COM1", "COM2", "COM3", "COM4"])
    
    def test_print(self):
        """Test print to selected printer"""
        printer_type = self.printer_type.currentText()
        
        if printer_type == "Windows Printer":
            printer_name = self.windows_printer_combo.currentText()
            if not printer_name or printer_name == "No printers found":
                QMessageBox.warning(self, "Error", "Please select a printer first")
                return
            
            # Test using Windows printing with ESC/POS and logo support
            try:
                from datetime import datetime
                original_printer = SettingsModel.get_setting('windows_printer_name', '')
                SettingsModel.set_setting('windows_printer_name', printer_name)
                
                pm = PrinterManager()
                test_bill = {
                    'bill_number': 'TEST-0001',
                    'date_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    'customer_name': 'Test Print',
                    'subtotal': 100.0,
                    'grand_total': 100.0,
                    'payment_method': 'Cash'
                }
                test_items = [{
                    'product_name': 'Printer Test Item',
                    'quantity': 1,
                    'unit': 'pcs',
                    'total': 100.0
                }]
                pm.print_receipt_windows(test_bill, test_items)
                SettingsModel.set_setting('windows_printer_name', original_printer)
                QMessageBox.information(self, "Success", f"Test print sent to {printer_name}!")
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Test print failed: {e}")
        
        elif printer_type == "Dummy":
            QMessageBox.information(self, "Dummy Mode", "Dummy mode - no actual printing occurs")
        
        else:
            QMessageBox.information(self, "Test Print", 
                f"To test {printer_type} printer, save settings first and try printing a bill.")
