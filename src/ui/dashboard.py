"""
dashboard.py — Fleet Dashboard tab.

Shows fleet-wide KPIs, SOH distribution, recent alerts, and quick stats.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPainter, QColor, QPen, QFont

from ui.theme import COLORS, soh_color
from ui.widgets import KPICard, AlertItem, SectionHeader, Card


class SOHDistributionChart(QWidget):
    """Horizontal stacked bar chart showing SOH distribution buckets."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._data = {"excellent": 0, "good": 0, "fair": 0, "poor": 0, "critical": 0}
        self._colors = {
            "excellent": COLORS["green"],
            "good":      COLORS["lime"],
            "fair":      COLORS["yellow"],
            "poor":      COLORS["orange"],
            "critical":  COLORS["red"],
        }
        self._labels = {
            "excellent": "≥90%",
            "good":      "80-89%",
            "fair":      "70-79%",
            "poor":      "60-69%",
            "critical":  "<60%",
        }

    def set_data(self, data: dict):
        self._data = data
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width() - 20
        h = self.height()
        total = sum(self._data.values())
        if total == 0:
            painter.setPen(QColor(COLORS["text_disabled"]))
            painter.setFont(QFont("Segoe UI", 12))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No data")
            painter.end()
            return

        # Draw horizontal stacked bar
        bar_y = 10
        bar_h = 28
        x = 10

        for key in ("excellent", "good", "fair", "poor", "critical"):
            count = self._data.get(key, 0)
            if count == 0:
                continue
            seg_w = max(int(w * count / total), 4)
            painter.setBrush(QColor(self._colors[key]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(x, bar_y, seg_w, bar_h, 4, 4)
            x += seg_w + 1

        # Legend
        legend_y = bar_y + bar_h + 16
        x = 10
        painter.setFont(QFont("Segoe UI", 10))
        for key in ("excellent", "good", "fair", "poor", "critical"):
            count = self._data.get(key, 0)
            color = QColor(self._colors[key])

            # Dot
            painter.setBrush(color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(x, legend_y + 2, 8, 8)

            # Label
            painter.setPen(QColor(COLORS["text_secondary"]))
            label = f"{key.capitalize()} ({self._labels[key]}): {count}"
            painter.drawText(x + 14, legend_y + 11, label)

            x += painter.fontMetrics().horizontalAdvance(label) + 30

        painter.end()


class StatusPieChart(QWidget):
    """Donut chart showing battery status distribution."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(160, 160)
        self.setMaximumSize(200, 200)
        self._data = {}
        self._colors = {
            "operational":  COLORS["green"],
            "degrading":    COLORS["yellow"],
            "maintenance":  COLORS["orange"],
            "retired":      COLORS["red"],
        }

    def set_data(self, data: dict):
        self._data = data
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        size = min(self.width(), self.height()) - 20
        x = (self.width() - size) // 2
        y = (self.height() - size) // 2

        total = sum(self._data.values())
        if total == 0:
            painter.setPen(QColor(COLORS["text_disabled"]))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No data")
            painter.end()
            return

        # Draw donut segments
        from PyQt6.QtCore import QRectF
        rect = QRectF(x, y, size, size)
        start_angle = 90 * 16  # Start from top

        for status in ("operational", "degrading", "maintenance", "retired"):
            count = self._data.get(status, 0)
            if count == 0:
                continue
            span = int(360 * 16 * count / total)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._colors[status]))
            painter.drawPie(rect, start_angle, span)
            start_angle += span

        # Cut out center for donut effect
        inner = size * 0.55
        ix = (self.width() - inner) / 2
        iy = (self.height() - inner) / 2
        painter.setBrush(QColor(COLORS["bg_secondary"]))
        painter.drawEllipse(QRectF(ix, iy, inner, inner))

        # Center text
        painter.setPen(QColor(COLORS["text_primary"]))
        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(total))

        painter.end()


class DashboardTab(QWidget):
    """Main dashboard with fleet KPIs, charts, and alerts."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(16)

        # ── Header ────────────────────────────────────────────────────
        header = QHBoxLayout()
        title = QLabel("Fleet Dashboard")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        header.addWidget(title)
        header.addStretch()

        self._sync_label = QLabel("Local Database")
        self._sync_label.setStyleSheet(f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;")
        header.addWidget(self._sync_label)
        main_layout.addLayout(header)

        # ── KPI Row ───────────────────────────────────────────────────
        kpi_layout = QHBoxLayout()
        kpi_layout.setSpacing(12)

        self.kpi_total = KPICard("Total Batteries", "0")
        self.kpi_avg_soh = KPICard("Avg Fleet SOH", "—")
        self.kpi_alerts = KPICard("Active Alerts", "0")
        self.kpi_needs_test = KPICard("Need Testing", "0")

        kpi_layout.addWidget(self.kpi_total)
        kpi_layout.addWidget(self.kpi_avg_soh)
        kpi_layout.addWidget(self.kpi_alerts)
        kpi_layout.addWidget(self.kpi_needs_test)
        main_layout.addLayout(kpi_layout)

        # ── Charts + Alerts Row ───────────────────────────────────────
        mid_layout = QHBoxLayout()
        mid_layout.setSpacing(16)

        # Left: SOH distribution + status pie
        charts_col = QVBoxLayout()
        charts_col.setSpacing(12)

        # SOH distribution card
        soh_card = Card()
        soh_lay = soh_card.get_layout()
        soh_lay.addWidget(SectionHeader("SOH Distribution"))
        self.soh_chart = SOHDistributionChart()
        soh_lay.addWidget(self.soh_chart)
        charts_col.addWidget(soh_card)

        # Status breakdown card
        status_card = Card()
        status_lay = status_card.get_layout()
        status_lay.addWidget(SectionHeader("Fleet Status"))

        status_content = QHBoxLayout()
        self.pie_chart = StatusPieChart()
        status_content.addWidget(self.pie_chart)

        # Legend
        legend_layout = QVBoxLayout()
        legend_layout.setSpacing(8)
        self._status_labels = {}
        for st in ("operational", "degrading", "maintenance", "retired"):
            row = QHBoxLayout()
            dot = QLabel()
            dot.setFixedSize(10, 10)
            from ui.theme import status_color as sc
            dot.setStyleSheet(f"background-color: {sc(st)}; border-radius: 5px;")
            row.addWidget(dot)
            lbl = QLabel(f"{st.capitalize()}: 0")
            lbl.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
            row.addWidget(lbl)
            row.addStretch()
            legend_layout.addLayout(row)
            self._status_labels[st] = lbl
        legend_layout.addStretch()
        status_content.addLayout(legend_layout)

        status_lay.addLayout(status_content)
        charts_col.addWidget(status_card)

        mid_layout.addLayout(charts_col, stretch=3)

        # Right: Alerts panel
        alerts_card = Card()
        alerts_lay = alerts_card.get_layout()
        alerts_lay.addWidget(SectionHeader("Recent Alerts"))

        self.alerts_scroll = QScrollArea()
        self.alerts_scroll.setWidgetResizable(True)
        self.alerts_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.alerts_container = QWidget()
        self.alerts_list_layout = QVBoxLayout(self.alerts_container)
        self.alerts_list_layout.setContentsMargins(0, 0, 0, 0)
        self.alerts_list_layout.setSpacing(4)
        self.alerts_list_layout.addStretch()
        self.alerts_scroll.setWidget(self.alerts_container)

        alerts_lay.addWidget(self.alerts_scroll)
        mid_layout.addWidget(alerts_card, stretch=2)

        main_layout.addLayout(mid_layout, stretch=1)

        # ── Bottom: Quick stats row ──────────────────────────────────
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(12)

        self.kpi_min_soh = KPICard("Lowest SOH", "—")
        self.kpi_max_soh = KPICard("Highest SOH", "—")
        self.kpi_avg_rdc = KPICard("Avg Resistance", "—")
        self.kpi_tested = KPICard("Tested Batteries", "0")

        bottom_layout.addWidget(self.kpi_min_soh)
        bottom_layout.addWidget(self.kpi_max_soh)
        bottom_layout.addWidget(self.kpi_avg_rdc)
        bottom_layout.addWidget(self.kpi_tested)
        main_layout.addLayout(bottom_layout)

    def refresh(self):
        """Refresh dashboard data from database."""
        stats = self.db.get_fleet_stats()

        # KPIs
        self.kpi_total.set_value(str(stats["total_batteries"]))
        if stats["avg_soh"] is not None:
            self.kpi_avg_soh.set_value(
                f"{stats['avg_soh']:.1f}%",
                soh_color(stats["avg_soh"]),
            )
        else:
            self.kpi_avg_soh.set_value("—")

        self.kpi_alerts.set_value(
            str(stats["active_alerts"]),
            COLORS["red"] if stats["active_alerts"] > 0 else COLORS["green"],
        )
        self.kpi_needs_test.set_value(
            str(stats["needs_test_count"]),
            COLORS["yellow"] if stats["needs_test_count"] > 0 else COLORS["green"],
        )

        # Bottom KPIs
        if stats["min_soh"] is not None:
            self.kpi_min_soh.set_value(f"{stats['min_soh']:.1f}%", soh_color(stats["min_soh"]))
        if stats["max_soh"] is not None:
            self.kpi_max_soh.set_value(f"{stats['max_soh']:.1f}%", soh_color(stats["max_soh"]))
        if stats["avg_rdc_mOhm"] is not None:
            self.kpi_avg_rdc.set_value(f"{stats['avg_rdc_mOhm']:.1f} mΩ")
        self.kpi_tested.set_value(f"{stats['tested_count']}")
        self.kpi_tested.set_subtitle(f"of {stats['total_batteries']} total")

        # SOH distribution chart
        self.soh_chart.set_data(stats["soh_distribution"])

        # Status pie chart
        by_status = stats["by_status"]
        self.pie_chart.set_data(by_status)
        for st, count in by_status.items():
            if st in self._status_labels:
                self._status_labels[st].setText(f"{st.capitalize()}: {count}")

        # Alerts
        # Clear existing
        while self.alerts_list_layout.count() > 1:
            item = self.alerts_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        alerts = self.db.get_active_alerts(limit=20)
        if not alerts:
            no_alerts = QLabel("No active alerts")
            no_alerts.setStyleSheet(f"color: {COLORS['text_disabled']}; font-size: 12px; padding: 20px; background: transparent;")
            no_alerts.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.alerts_list_layout.insertWidget(0, no_alerts)
        else:
            for i, alert in enumerate(alerts):
                self.alerts_list_layout.insertWidget(i, AlertItem(alert))
