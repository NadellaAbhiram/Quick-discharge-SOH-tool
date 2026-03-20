"""
maintenance.py — Maintenance & Alerts tab.

Tracks maintenance schedules, displays alerts, and manages battery servicing.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from PyQt6.QtWidgets import (
    QComboBox, QDateEdit, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QColor

from ui.theme import COLORS, severity_color, status_color
from ui.widgets import AlertItem, Card, SectionHeader


class MaintenanceTab(QWidget):
    """Maintenance scheduling, alerts management, and service logging."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(16)

        # Header
        title = QLabel("Maintenance & Alerts")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        main_layout.addWidget(title)

        # ── Alerts Section ────────────────────────────────────────────
        alerts_card = Card()
        alerts_lay = alerts_card.get_layout()
        alerts_header = QHBoxLayout()
        alerts_title = QLabel("Active Alerts")
        alerts_title.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {COLORS['text_primary']}; background: transparent;")
        alerts_header.addWidget(alerts_title)
        alerts_header.addStretch()
        self._alert_count_label = QLabel("0 alerts")
        self._alert_count_label.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
        alerts_header.addWidget(self._alert_count_label)
        alerts_lay.addLayout(alerts_header)

        self.alerts_table = QTableWidget()
        self.alerts_table.setAlternatingRowColors(True)
        self.alerts_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.alerts_table.verticalHeader().setVisible(False)
        self.alerts_table.setColumnCount(5)
        self.alerts_table.setHorizontalHeaderLabels(["Severity", "Battery ID", "Type", "Message", "Date"])
        header = self.alerts_table.horizontalHeader()
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for col in (0, 1, 2, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        alerts_lay.addWidget(self.alerts_table)

        # Resolve button
        resolve_row = QHBoxLayout()
        resolve_row.addStretch()
        self.resolve_btn = QPushButton("Resolve Selected Alert")
        self.resolve_btn.setProperty("class", "secondary")
        self.resolve_btn.clicked.connect(self._resolve_alert)
        resolve_row.addWidget(self.resolve_btn)
        alerts_lay.addLayout(resolve_row)

        main_layout.addWidget(alerts_card)

        # ── Log Maintenance Section ───────────────────────────────────
        log_card = Card()
        log_lay = log_card.get_layout()
        log_lay.addWidget(SectionHeader("Log Maintenance"))

        form_grid = QHBoxLayout()
        form_grid.setSpacing(12)

        # Battery ID
        col1 = QVBoxLayout()
        col1.addWidget(QLabel("Battery ID:"))
        self.maint_battery_input = QLineEdit()
        self.maint_battery_input.setPlaceholderText("Battery ID")
        col1.addWidget(self.maint_battery_input)
        form_grid.addLayout(col1)

        # Type
        col2 = QVBoxLayout()
        col2.addWidget(QLabel("Type:"))
        self.maint_type_combo = QComboBox()
        self.maint_type_combo.addItems([
            "Inspection", "Cell Balancing", "Deep Discharge/Recharge",
            "Thermal Check", "Resistance Test", "Physical Repair",
            "Storage Maintenance", "Capacity Verification", "Retirement",
        ])
        col2.addWidget(self.maint_type_combo)
        form_grid.addLayout(col2)

        # Next due
        col3 = QVBoxLayout()
        col3.addWidget(QLabel("Next Due:"))
        self.next_due_date = QDateEdit()
        self.next_due_date.setCalendarPopup(True)
        self.next_due_date.setDate(QDate.currentDate().addDays(30))
        col3.addWidget(self.next_due_date)
        form_grid.addLayout(col3)

        # Operator
        col4 = QVBoxLayout()
        col4.addWidget(QLabel("Operator:"))
        self.maint_operator_input = QLineEdit()
        self.maint_operator_input.setPlaceholderText("Your name")
        col4.addWidget(self.maint_operator_input)
        form_grid.addLayout(col4)

        log_lay.addLayout(form_grid)

        # Description
        desc_row = QVBoxLayout()
        desc_row.addWidget(QLabel("Description:"))
        self.maint_desc_input = QTextEdit()
        self.maint_desc_input.setMaximumHeight(60)
        self.maint_desc_input.setPlaceholderText("What was done...")
        desc_row.addWidget(self.maint_desc_input)
        log_lay.addLayout(desc_row)

        # Save button
        save_row = QHBoxLayout()
        save_row.addStretch()
        self.log_btn = QPushButton("Log Maintenance")
        self.log_btn.clicked.connect(self._log_maintenance)
        save_row.addWidget(self.log_btn)
        log_lay.addLayout(save_row)

        main_layout.addWidget(log_card)

        # ── Upcoming Maintenance Section ──────────────────────────────
        upcoming_card = Card()
        upcoming_lay = upcoming_card.get_layout()
        upcoming_lay.addWidget(SectionHeader("Upcoming Maintenance"))

        self.upcoming_table = QTableWidget()
        self.upcoming_table.setAlternatingRowColors(True)
        self.upcoming_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.upcoming_table.verticalHeader().setVisible(False)
        self.upcoming_table.setColumnCount(5)
        self.upcoming_table.setHorizontalHeaderLabels(["Battery ID", "Type", "Due Date", "Operator", "Description"])
        header2 = self.upcoming_table.horizontalHeader()
        header2.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for col in range(4):
            header2.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        upcoming_lay.addWidget(self.upcoming_table)
        main_layout.addWidget(upcoming_card)

    def _resolve_alert(self):
        rows = self.alerts_table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "No Selection", "Please select an alert to resolve.")
            return
        row = rows[0].row()
        alert_id = self.alerts_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if alert_id:
            self.db.resolve_alert(alert_id)
            self.refresh()

    def _log_maintenance(self):
        bid = self.maint_battery_input.text().strip()
        if not bid:
            QMessageBox.warning(self, "No Battery ID", "Please enter a battery ID.")
            return

        if not self.db.battery_exists(bid):
            reply = QMessageBox.question(
                self, "Battery Not Found",
                f"Battery {bid} doesn't exist yet. Register it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.db.add_battery(bid)
            else:
                return

        maint_type = self.maint_type_combo.currentText().lower().replace(" ", "_").replace("/", "_")
        next_due = self.next_due_date.date().toString("yyyy-MM-dd")
        desc = self.maint_desc_input.toPlainText().strip()
        operator = self.maint_operator_input.text().strip()

        self.db.add_maintenance_log(
            bid, maint_type,
            description=desc,
            operator=operator,
            next_due_date=next_due,
        )

        # If retirement, update status
        if "retirement" in maint_type:
            self.db.update_battery(bid, status="retired")

        QMessageBox.information(self, "Logged", f"Maintenance logged for {bid}")
        self.maint_desc_input.clear()
        self.refresh()

    def refresh(self):
        """Reload alerts and upcoming maintenance from database."""
        # Active alerts
        alerts = self.db.get_active_alerts(limit=50)
        self.alerts_table.setRowCount(len(alerts))
        self._alert_count_label.setText(f"{len(alerts)} alerts")

        for row, alert in enumerate(alerts):
            sev = alert.get("severity", "info")
            color = severity_color(sev)

            sev_item = QTableWidgetItem(sev.upper())
            sev_item.setForeground(QColor(color))
            sev_item.setData(Qt.ItemDataRole.UserRole, alert.get("alert_id"))
            self.alerts_table.setItem(row, 0, sev_item)

            self.alerts_table.setItem(row, 1, QTableWidgetItem(alert.get("battery_id", "")))
            self.alerts_table.setItem(row, 2, QTableWidgetItem(alert.get("alert_type", "")))
            self.alerts_table.setItem(row, 3, QTableWidgetItem(alert.get("message", "")))
            self.alerts_table.setItem(row, 4, QTableWidgetItem(alert.get("created_at", "")[:10]))

        # Overdue
        overdue = self.db.get_overdue_maintenance()
        upcoming = self.db.get_upcoming_maintenance(days=60)
        all_maint = overdue + upcoming

        self.upcoming_table.setRowCount(len(all_maint))
        for row, m in enumerate(all_maint):
            self.upcoming_table.setItem(row, 0, QTableWidgetItem(m.get("battery_id", "")))
            self.upcoming_table.setItem(row, 1, QTableWidgetItem(m.get("maint_type", "")))

            due = m.get("next_due_date", "")
            due_item = QTableWidgetItem(due[:10] if due else "—")
            # Color overdue red
            if due and due < datetime.now().isoformat():
                due_item.setForeground(QColor(COLORS["red"]))
            self.upcoming_table.setItem(row, 2, due_item)

            self.upcoming_table.setItem(row, 3, QTableWidgetItem(m.get("operator", "")))
            self.upcoming_table.setItem(row, 4, QTableWidgetItem(m.get("description", "")))
