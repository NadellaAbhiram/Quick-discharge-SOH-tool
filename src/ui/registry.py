"""
registry.py — Battery Registry tab.

Searchable, filterable fleet table with detail panel.
"""

from __future__ import annotations

import json
from datetime import datetime

from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QSplitter,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor

from ui.theme import COLORS, soh_color, status_color
from ui.widgets import SectionHeader, SOHBar, StatusBadge, Card


class BatteryDetailPanel(QWidget):
    """Right-side detail panel showing selected battery info + SOH history."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setMinimumWidth(320)
        self.setMaximumWidth(420)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self._title = QLabel("Select a battery")
        self._title.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        layout.addWidget(self._title)

        self._status_badge = StatusBadge("operational")
        layout.addWidget(self._status_badge)

        # Info grid
        self._info_labels = {}
        info_card = Card()
        info_lay = info_card.get_layout()
        for field in ("Pack Type", "Location", "Assigned To", "Purchase Date", "Last Test"):
            row = QHBoxLayout()
            key_lbl = QLabel(field + ":")
            key_lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
            key_lbl.setFixedWidth(100)
            val_lbl = QLabel("—")
            val_lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_primary']}; background: transparent;")
            row.addWidget(key_lbl)
            row.addWidget(val_lbl, stretch=1)
            info_lay.addLayout(row)
            self._info_labels[field] = val_lbl
        layout.addWidget(info_card)

        # SOH section
        layout.addWidget(SectionHeader("Current SOH"))
        self._soh_bar = SOHBar()
        layout.addWidget(self._soh_bar)

        self._soh_method = QLabel("")
        self._soh_method.setStyleSheet(f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;")
        layout.addWidget(self._soh_method)

        # Measurements
        self._meas_labels = {}
        meas_card = Card()
        meas_lay = meas_card.get_layout()
        meas_lay.addWidget(SectionHeader("Measurements"))
        for field in ("R_DC", "Surge", "Imbalance", "Q Measured", "I Stable"):
            row = QHBoxLayout()
            key_lbl = QLabel(field + ":")
            key_lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
            key_lbl.setFixedWidth(90)
            val_lbl = QLabel("—")
            val_lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_primary']}; background: transparent;")
            row.addWidget(key_lbl)
            row.addWidget(val_lbl, stretch=1)
            meas_lay.addLayout(row)
            self._meas_labels[field] = val_lbl
        layout.addWidget(meas_card)

        # History section
        layout.addWidget(SectionHeader("SOH History"))
        self._history_area = QScrollArea()
        self._history_area.setWidgetResizable(True)
        self._history_area.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        self._history_container = QWidget()
        self._history_layout = QVBoxLayout(self._history_container)
        self._history_layout.setContentsMargins(0, 0, 0, 0)
        self._history_layout.setSpacing(4)
        self._history_layout.addStretch()
        self._history_area.setWidget(self._history_container)
        layout.addWidget(self._history_area, stretch=1)

    def show_battery(self, battery_id: str):
        bat = self.db.get_battery(battery_id)
        if not bat:
            return

        self._title.setText(battery_id)
        self._status_badge.set_status(bat.get("status", "operational"))

        self._info_labels["Pack Type"].setText(bat.get("pack_type", "—"))
        self._info_labels["Location"].setText(bat.get("location", "—") or "—")
        self._info_labels["Assigned To"].setText(bat.get("assigned_to", "—") or "—")
        self._info_labels["Purchase Date"].setText(bat.get("purchase_date", "—") or "—")

        # Latest SOH
        latest = self.db.get_latest_soh(battery_id)
        if latest:
            self._info_labels["Last Test"].setText(latest.get("test_date", "—")[:10])
            self._soh_bar.set_soh(latest.get("soh_primary_pct"))
            method = latest.get("soh_method", "")
            self._soh_method.setText(f"Method: {method}" if method else "")

            self._meas_labels["R_DC"].setText(
                f"{latest['r_dc_cell_mOhm']:.1f} mΩ/cell" if latest.get("r_dc_cell_mOhm") else "—"
            )
            self._meas_labels["Surge"].setText(
                f"{latest['surge_mV']:.0f} mV" if latest.get("surge_mV") else "—"
            )
            self._meas_labels["Imbalance"].setText(
                f"{latest['max_imbalance_mV']:.0f} mV" if latest.get("max_imbalance_mV") else "—"
            )
            self._meas_labels["Q Measured"].setText(
                f"{latest['q_measured_mAh']:.0f} mAh" if latest.get("q_measured_mAh") else "—"
            )
            self._meas_labels["I Stable"].setText(
                f"{latest['i_stable_A']:.1f} A" if latest.get("i_stable_A") else "—"
            )
        else:
            self._info_labels["Last Test"].setText("Never")
            self._soh_bar.set_soh(None)
            self._soh_method.setText("")
            for lbl in self._meas_labels.values():
                lbl.setText("—")

        # History
        while self._history_layout.count() > 1:
            item = self._history_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        history = self.db.get_soh_history(battery_id, limit=20)
        if not history:
            no_data = QLabel("No test history")
            no_data.setStyleSheet(f"color: {COLORS['text_disabled']}; font-size: 12px; background: transparent;")
            self._history_layout.insertWidget(0, no_data)
        else:
            for i, test in enumerate(history):
                row = QFrame()
                row.setStyleSheet(f"""
                    QFrame {{ background: {COLORS['bg_tertiary']}; border-radius: 6px; }}
                """)
                rl = QHBoxLayout(row)
                rl.setContentsMargins(10, 6, 10, 6)

                date_lbl = QLabel(test.get("test_date", "")[:10])
                date_lbl.setStyleSheet(f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;")
                rl.addWidget(date_lbl)

                soh = test.get("soh_primary_pct")
                soh_lbl = QLabel(f"{soh:.1f}%" if soh else "—")
                color = soh_color(soh) if soh else COLORS['text_disabled']
                soh_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {color}; background: transparent;")
                rl.addWidget(soh_lbl)

                method_lbl = QLabel(test.get("soh_method", ""))
                method_lbl.setStyleSheet(f"font-size: 10px; color: {COLORS['text_disabled']}; background: transparent;")
                rl.addWidget(method_lbl)
                rl.addStretch()

                self._history_layout.insertWidget(i, row)


class RegistryTab(QWidget):
    """Battery registry with searchable/filterable table and detail panel."""

    battery_selected = pyqtSignal(str)

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        title = QLabel("Battery Registry")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        header.addWidget(title)
        header.addStretch()

        self.add_btn = QPushButton("+ Add Battery")
        header.addWidget(self.add_btn)
        main_layout.addLayout(header)

        # Filter bar
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by ID, name, location...")
        self.search_input.setMinimumWidth(250)
        self.search_input.textChanged.connect(self._on_filter_changed)
        filter_bar.addWidget(self.search_input)

        self.status_filter = QComboBox()
        self.status_filter.addItems(["All Status", "Operational", "Degrading", "Maintenance", "Retired"])
        self.status_filter.currentTextChanged.connect(self._on_filter_changed)
        filter_bar.addWidget(self.status_filter)

        filter_bar.addWidget(QLabel("SOH:"))
        self.soh_min_input = QLineEdit("0")
        self.soh_min_input.setFixedWidth(50)
        self.soh_min_input.editingFinished.connect(self._on_filter_changed)
        filter_bar.addWidget(self.soh_min_input)
        filter_bar.addWidget(QLabel("–"))
        self.soh_max_input = QLineEdit("100")
        self.soh_max_input.setFixedWidth(50)
        self.soh_max_input.editingFinished.connect(self._on_filter_changed)
        filter_bar.addWidget(self.soh_max_input)
        filter_bar.addWidget(QLabel("%"))

        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["ID ↑", "ID ↓", "SOH ↑", "SOH ↓", "Last Test ↑", "Last Test ↓", "Status"])
        self.sort_combo.currentTextChanged.connect(self._on_filter_changed)
        filter_bar.addWidget(self.sort_combo)

        filter_bar.addStretch()

        self._count_label = QLabel("0 batteries")
        self._count_label.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
        filter_bar.addWidget(self._count_label)

        main_layout.addLayout(filter_bar)

        # Splitter: table + detail
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)

        # Table
        self.table = QTableWidget()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "Battery ID", "Status", "SOH %", "R_DC (mΩ)", "Imbalance (mV)", "Last Test", "Location"
        ])
        header_view = self.table.horizontalHeader()
        header_view.setStretchLastSection(True)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 7):
            header_view.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.table)

        # Detail panel
        self.detail_panel = BatteryDetailPanel(self.db)
        splitter.addWidget(self.detail_panel)

        splitter.setSizes([600, 350])
        main_layout.addWidget(splitter, stretch=1)

    def _on_filter_changed(self, *_):
        self.refresh()

    def _on_selection_changed(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            battery_id = self.table.item(rows[0].row(), 0).text()
            self.detail_panel.show_battery(battery_id)
            self.battery_selected.emit(battery_id)

    def refresh(self):
        """Reload table from database with current filters."""
        status_text = self.status_filter.currentText()
        status = status_text.lower() if status_text != "All Status" else None

        search = self.search_input.text().strip() or None

        try:
            soh_min = float(self.soh_min_input.text())
        except ValueError:
            soh_min = 0
        try:
            soh_max = float(self.soh_max_input.text())
        except ValueError:
            soh_max = 100

        sort_text = self.sort_combo.currentText()
        sort_map = {
            "ID ↑": ("battery_id", "ASC"),
            "ID ↓": ("battery_id", "DESC"),
            "SOH ↑": ("soh", "ASC"),
            "SOH ↓": ("soh", "DESC"),
            "Last Test ↑": ("last_test", "ASC"),
            "Last Test ↓": ("last_test", "DESC"),
            "Status": ("status", "ASC"),
        }
        sort_by, sort_dir = sort_map.get(sort_text, ("battery_id", "ASC"))

        batteries = self.db.get_batteries_with_latest_soh(
            status=status,
            soh_min=soh_min if soh_min > 0 else None,
            soh_max=soh_max if soh_max < 100 else None,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )

        self.table.setRowCount(len(batteries))
        for row, bat in enumerate(batteries):
            # ID
            id_item = QTableWidgetItem(bat["battery_id"])
            id_item.setFlags(id_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 0, id_item)

            # Status
            st = bat.get("status", "operational")
            st_item = QTableWidgetItem(st.capitalize())
            st_item.setForeground(QColor(status_color(st)))
            st_item.setFlags(st_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 1, st_item)

            # SOH
            soh = bat.get("soh_primary_pct")
            soh_text = f"{soh:.1f}" if soh else "—"
            soh_item = QTableWidgetItem(soh_text)
            if soh:
                soh_item.setForeground(QColor(soh_color(soh)))
            soh_item.setFlags(soh_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 2, soh_item)

            # R_DC
            rdc = bat.get("r_dc_cell_mOhm")
            rdc_item = QTableWidgetItem(f"{rdc:.1f}" if rdc else "—")
            rdc_item.setFlags(rdc_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 3, rdc_item)

            # Imbalance
            imb = bat.get("max_imbalance_mV")
            imb_item = QTableWidgetItem(f"{imb:.0f}" if imb else "—")
            imb_item.setFlags(imb_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 4, imb_item)

            # Last test
            test_date = bat.get("last_test_date", "")
            date_item = QTableWidgetItem(test_date[:10] if test_date else "Never")
            date_item.setFlags(date_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 5, date_item)

            # Location
            loc_item = QTableWidgetItem(bat.get("location", "") or "—")
            loc_item.setFlags(loc_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 6, loc_item)

        self._count_label.setText(f"{len(batteries)} batteries")
