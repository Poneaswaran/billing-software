from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem, 
    QDateEdit, QPushButton, QLabel, QHeaderView
)
from PyQt6.QtCore import QDate, Qt
from app.models import BillModel

from app.ui_styles import TOTAL_LABEL_STYLE

class ReportsDialog(QDialog):
    PAGE_SIZE = 500

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sales Reports")
        self.resize(900, 700)
        self.current_page = 0
        self.total_count = 0
        self.last_range = None
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout()
        layout.setSpacing(20)
        layout.setContentsMargins(20, 20, 20, 20)

        # Filters
        filter_layout = QHBoxLayout()
        self.start_date = QDateEdit(QDate.currentDate())
        self.start_date.setCalendarPopup(True)
        self.end_date = QDateEdit(QDate.currentDate())
        self.end_date.setCalendarPopup(True)
        
        btn_generate = QPushButton("Generate Report")
        btn_generate.setObjectName("primaryBtn")
        btn_generate.clicked.connect(self.generate_report)

        btn_export = QPushButton("Export to Excel")
        btn_export.setStyleSheet("background-color: #4CAF50; color: white;")
        btn_export.clicked.connect(self.export_to_excel)
        
        filter_layout.addWidget(QLabel("Start Date:"))
        filter_layout.addWidget(self.start_date)
        filter_layout.addWidget(QLabel("End Date:"))
        filter_layout.addWidget(self.end_date)
        filter_layout.addWidget(btn_generate)
        filter_layout.addWidget(btn_export)
        layout.addLayout(filter_layout)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Date", "Bill No", "Customer", "Payment", "Total"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        # Pagination + Summary
        bottom_layout = QHBoxLayout()
        self.btn_prev = QPushButton("◀ Prev")
        self.btn_prev.clicked.connect(self.prev_page)
        self.btn_prev.setEnabled(False)
        self.lbl_page = QLabel("No report generated")
        self.btn_next = QPushButton("Next ▶")
        self.btn_next.clicked.connect(self.next_page)
        self.btn_next.setEnabled(False)

        self.lbl_total_sales = QLabel("Total Sales: ₹0.00")
        self.lbl_total_sales.setStyleSheet(TOTAL_LABEL_STYLE)
        self.lbl_total_sales.setAlignment(Qt.AlignmentFlag.AlignRight)

        bottom_layout.addWidget(self.btn_prev)
        bottom_layout.addWidget(self.lbl_page)
        bottom_layout.addWidget(self.btn_next)
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.lbl_total_sales)
        layout.addLayout(bottom_layout)

        self.setLayout(layout)

    def generate_report(self):
        start = self.start_date.date().toString("yyyy-MM-dd")
        end = self.end_date.date().toString("yyyy-MM-dd")
        self.last_range = (f"{start} 00:00:00", f"{end} 23:59:59")
        self.current_page = 0
        self.total_count, total_sales = BillModel.get_report_summary(*self.last_range)
        self.lbl_total_sales.setText(f"Total Sales ({self.total_count} bills): ₹{total_sales:.2f}")
        self._load_page()

    def _load_page(self):
        if not self.last_range:
            return
        start_ts, end_ts = self.last_range
        offset = self.current_page * self.PAGE_SIZE
        self.current_bills = BillModel.get_report_bills_paginated(
            start_ts, end_ts, limit=self.PAGE_SIZE, offset=offset
        )

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(self.current_bills))
            for row, bill in enumerate(self.current_bills):
                self.table.setItem(row, 0, QTableWidgetItem(bill['date_time']))
                self.table.setItem(row, 1, QTableWidgetItem(bill['bill_number']))
                self.table.setItem(row, 2, QTableWidgetItem(bill['customer_name'] or "Walk-in"))
                self.table.setItem(row, 3, QTableWidgetItem(bill['payment_method']))
                self.table.setItem(row, 4, QTableWidgetItem(f"₹{bill['grand_total']:.2f}"))
        finally:
            self.table.setUpdatesEnabled(True)

        if self.total_count == 0:
            self.lbl_page.setText("0 bills")
        else:
            start_idx = offset + 1
            end_idx = min(offset + len(self.current_bills), self.total_count)
            self.lbl_page.setText(f"Showing {start_idx}–{end_idx} of {self.total_count}")
        self.btn_prev.setEnabled(self.current_page > 0)
        self.btn_next.setEnabled((offset + self.PAGE_SIZE) < self.total_count)

    def prev_page(self):
        if self.current_page > 0:
            self.current_page -= 1
            self._load_page()

    def next_page(self):
        if (self.current_page + 1) * self.PAGE_SIZE < self.total_count:
            self.current_page += 1
            self._load_page()

    def export_to_excel(self):
        if not self.last_range or self.total_count == 0:
            from app.ui_error_handler import show_error
            show_error(self, "No Data", "Generate a report first.")
            return

        from PyQt6.QtWidgets import QFileDialog
        import pandas as pd
        import os

        filename, _ = QFileDialog.getSaveFileName(self, "Save Excel", "", "Excel Files (*.xlsx)")
        if filename:
            if not filename.endswith('.xlsx'):
                filename += '.xlsx'
            
            try:
                export_rows = BillModel.get_report_bills_for_export(*self.last_range)
                df = pd.DataFrame(export_rows)
                # Select and rename columns for better report
                cols = ['date_time', 'bill_number', 'customer_name', 'payment_method', 'grand_total']
                df = df[cols]
                df.columns = ['Date', 'Bill No', 'Customer', 'Payment Method', 'Total']
                
                df.to_excel(filename, index=False)
                from app.ui_error_handler import show_info
                show_info(self, "Success", f"Report saved to {filename}")
                
                # Auto open
                os.startfile(filename) # Windows only
            except Exception as e:
                from app.ui_error_handler import show_error
                show_error(self, "Export Error", str(e))
