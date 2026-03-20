"""
reports.py — Reports tab for fleet health reporting and data export.

Generates fleet health summaries, trend analysis, and CSV/PDF exports.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget, QHeaderView,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QFont

from ui.theme import COLORS, soh_color, status_color
from ui.widgets import Card, KPICard, SectionHeader


class FleetTrendChart(QWidget):
    """Simple bar chart showing SOH distribution as vertical bars."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self._data = []  # list of (label, value, color)

    def set_data(self, data: list[tuple[str, float, str]]):
        self._data = data
        self.update()

    def paintEvent(self, event):
        if not self._data:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width() - 40
        h = self.height() - 50
        max_val = max(v for _, v, _ in self._data) if self._data else 1
        if max_val == 0:
            max_val = 1

        bar_w = min(60, w // (len(self._data) + 1))
        gap = max(4, (w - bar_w * len(self._data)) // (len(self._data) + 1))

        x = 20 + gap
        for label, value, color in self._data:
            bar_h = int(h * value / max_val)
            y = h - bar_h + 20

            painter.setBrush(QColor(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(x, y, bar_w, bar_h, 4, 4)

            # Value on top
            painter.setPen(QColor(COLORS["text_primary"]))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(x, y - 4, bar_w, 14, Qt.AlignmentFlag.AlignCenter, str(int(value)))

            # Label at bottom
            painter.setPen(QColor(COLORS["text_secondary"]))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(x - 5, h + 22, bar_w + 10, 20, Qt.AlignmentFlag.AlignCenter, label)

            x += bar_w + gap

        painter.end()


class ReportsTab(QWidget):
    """Fleet health reports, export tools, and trend visualization."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(16)

        # Header
        header = QHBoxLayout()
        title = QLabel("Fleet Reports")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        header.addWidget(title)
        header.addStretch()
        main_layout.addLayout(header)

        # ── KPI Summary Row ───────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self.kpi_total = KPICard("Fleet Size", "0")
        self.kpi_tested = KPICard("With SOH Data", "0")
        self.kpi_avg = KPICard("Avg SOH", "—")
        self.kpi_operational = KPICard("Operational", "0")
        kpi_row.addWidget(self.kpi_total)
        kpi_row.addWidget(self.kpi_tested)
        kpi_row.addWidget(self.kpi_avg)
        kpi_row.addWidget(self.kpi_operational)
        main_layout.addLayout(kpi_row)

        # ── Chart ─────────────────────────────────────────────────────
        chart_card = Card()
        chart_lay = chart_card.get_layout()
        chart_lay.addWidget(SectionHeader("SOH Distribution"))
        self.chart = FleetTrendChart()
        chart_lay.addWidget(self.chart)
        main_layout.addWidget(chart_card)

        # ── Full Fleet Table ──────────────────────────────────────────
        table_card = Card()
        table_lay = table_card.get_layout()

        table_header = QHBoxLayout()
        table_header.addWidget(SectionHeader("Full Fleet Data"))
        table_header.addStretch()

        self.export_csv_btn = QPushButton("Export CSV")
        self.export_csv_btn.setProperty("class", "secondary")
        self.export_csv_btn.clicked.connect(self._export_csv)
        table_header.addWidget(self.export_csv_btn)

        self.export_json_btn = QPushButton("Export JSON")
        self.export_json_btn.setProperty("class", "secondary")
        self.export_json_btn.clicked.connect(self._export_json)
        table_header.addWidget(self.export_json_btn)

        table_lay.addLayout(table_header)

        self.fleet_table = QTableWidget()
        self.fleet_table.setAlternatingRowColors(True)
        self.fleet_table.verticalHeader().setVisible(False)
        self.fleet_table.setColumnCount(8)
        self.fleet_table.setHorizontalHeaderLabels([
            "Battery ID", "Status", "SOH %", "Method", "R_DC (mΩ)",
            "Imbalance (mV)", "Last Test", "Location"
        ])
        h = self.fleet_table.horizontalHeader()
        h.setStretchLastSection(True)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 8):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        table_lay.addWidget(self.fleet_table)
        main_layout.addWidget(table_card, stretch=1)

    def refresh(self):
        stats = self.db.get_fleet_stats()

        self.kpi_total.set_value(str(stats["total_batteries"]))
        self.kpi_tested.set_value(str(stats["tested_count"]))
        if stats["avg_soh"] is not None:
            self.kpi_avg.set_value(f"{stats['avg_soh']:.1f}%", soh_color(stats["avg_soh"]))
        self.kpi_operational.set_value(str(stats["by_status"].get("operational", 0)))

        # Chart
        dist = stats["soh_distribution"]
        chart_data = [
            ("≥90%", dist.get("excellent", 0), COLORS["green"]),
            ("80-89%", dist.get("good", 0), COLORS["lime"]),
            ("70-79%", dist.get("fair", 0), COLORS["yellow"]),
            ("60-69%", dist.get("poor", 0), COLORS["orange"]),
            ("<60%", dist.get("critical", 0), COLORS["red"]),
        ]
        self.chart.set_data(chart_data)

        # Fleet table
        batteries = self.db.get_batteries_with_latest_soh(limit=10000)
        self.fleet_table.setRowCount(len(batteries))
        for row, bat in enumerate(batteries):
            self.fleet_table.setItem(row, 0, QTableWidgetItem(bat["battery_id"]))

            st = bat.get("status", "")
            st_item = QTableWidgetItem(st.capitalize())
            st_item.setForeground(QColor(status_color(st)))
            self.fleet_table.setItem(row, 1, st_item)

            soh = bat.get("soh_primary_pct")
            soh_item = QTableWidgetItem(f"{soh:.1f}" if soh else "—")
            if soh:
                soh_item.setForeground(QColor(soh_color(soh)))
            self.fleet_table.setItem(row, 2, soh_item)

            self.fleet_table.setItem(row, 3, QTableWidgetItem(bat.get("soh_method", "") or "—"))

            rdc = bat.get("r_dc_cell_mOhm")
            self.fleet_table.setItem(row, 4, QTableWidgetItem(f"{rdc:.1f}" if rdc else "—"))

            imb = bat.get("max_imbalance_mV")
            self.fleet_table.setItem(row, 5, QTableWidgetItem(f"{imb:.0f}" if imb else "—"))

            td = bat.get("last_test_date", "")
            self.fleet_table.setItem(row, 6, QTableWidgetItem(td[:10] if td else "—"))

            self.fleet_table.setItem(row, 7, QTableWidgetItem(bat.get("location", "") or "—"))

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Fleet CSV", str(Path.home() / "fleet_report.csv"),
            "CSV Files (*.csv)"
        )
        if not path:
            return

        batteries = self.db.get_batteries_with_latest_soh(limit=100000)
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "Battery ID", "Status", "SOH %", "Method", "R_DC (mΩ)",
                "Imbalance (mV)", "Last Test", "Location", "Pack Type",
                "Q Measured (mAh)", "Assigned To",
            ])
            for bat in batteries:
                writer.writerow([
                    bat["battery_id"],
                    bat.get("status", ""),
                    f"{bat['soh_primary_pct']:.1f}" if bat.get("soh_primary_pct") else "",
                    bat.get("soh_method", ""),
                    f"{bat['r_dc_cell_mOhm']:.1f}" if bat.get("r_dc_cell_mOhm") else "",
                    f"{bat['max_imbalance_mV']:.0f}" if bat.get("max_imbalance_mV") else "",
                    bat.get("last_test_date", "")[:10] if bat.get("last_test_date") else "",
                    bat.get("location", ""),
                    bat.get("pack_type", ""),
                    f"{bat['q_measured_mAh']:.0f}" if bat.get("q_measured_mAh") else "",
                    bat.get("assigned_to", ""),
                ])

        QMessageBox.information(self, "Exported", f"Fleet report exported to:\n{path}")

    def _export_json(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Fleet JSON", str(Path.home() / "fleet_data.json"),
            "JSON Files (*.json)"
        )
        if not path:
            return

        data = self.db.export_fleet_json()
        with open(path, "w") as f:
            json.dump(data, f, indent=2, default=str)

        QMessageBox.information(self, "Exported", f"Fleet data exported to:\n{path}")
