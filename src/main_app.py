"""
main_app.py — Aereo Battery Fleet Manager

PyQt6 desktop application for UAV battery fleet health management.
Integrates with soh_engine.py for SOH analysis and a shared OneDrive
Excel file for centralized fleet data storage.

Shared data workflow:
  1. Download AereoFleet_BatteryDatabase.xlsx from OneDrive
  2. Settings → Import Fleet Excel
  3. Do your work
  4. Settings → Export Fleet Excel
  5. Upload the exported file back to OneDrive (replace old file)

Usage:
    python main_app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QSizePolicy, QStackedWidget, QStatusBar, QVBoxLayout,
    QWidget,
)
from PyQt6.QtCore import Qt, QSize, QTimer
from PyQt6.QtGui import QFont, QIcon

from database import FleetDatabase
from ui.theme import COLORS, GLOBAL_STYLE
from ui.dashboard import DashboardTab
from ui.registry import RegistryTab
from ui.analyse import AnalyseTab
from ui.maintenance import MaintenanceTab
from ui.reports import ReportsTab
from ui.settings import SettingsTab


# ─── Sidebar Navigation ──────────────────────────────────────────────────

class NavButton(QPushButton):
    """Sidebar navigation button with icon-like label."""

    def __init__(self, label: str, icon_char: str = "", parent=None):
        super().__init__(parent)
        self.setText(f"  {icon_char}  {label}")
        self.setCheckable(True)
        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._update_style(False)

    def _update_style(self, active: bool):
        if active:
            self.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS['accent_muted']};
                    color: {COLORS['accent']};
                    border: none;
                    border-left: 3px solid {COLORS['accent']};
                    border-radius: 0px;
                    padding: 0 16px;
                    font-size: 13px;
                    font-weight: 600;
                    text-align: left;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background-color: transparent;
                    color: {COLORS['text_secondary']};
                    border: none;
                    border-left: 3px solid transparent;
                    border-radius: 0px;
                    padding: 0 16px;
                    font-size: 13px;
                    font-weight: 500;
                    text-align: left;
                }}
                QPushButton:hover {{
                    background-color: {COLORS['bg_hover']};
                    color: {COLORS['text_primary']};
                }}
            """)

    def set_active(self, active: bool):
        self.setChecked(active)
        self._update_style(active)


class Sidebar(QWidget):
    """Left sidebar with navigation buttons and branding."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(230)
        self.setStyleSheet(f"""
            Sidebar {{
                background-color: {COLORS['bg_secondary']};
                border-right: 1px solid {COLORS['border_light']};
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Logo / brand
        brand = QWidget()
        brand.setFixedHeight(80)
        brand.setStyleSheet(f"background-color: {COLORS['bg_secondary']};")
        brand_layout = QVBoxLayout(brand)
        brand_layout.setContentsMargins(20, 16, 20, 8)

        # Brand row: icon + name
        brand_row_layout = QHBoxLayout()
        brand_row_layout.setSpacing(10)
        brand_row_layout.setContentsMargins(0, 0, 0, 0)

        brand_icon = QLabel("⚡")
        brand_icon.setFixedSize(32, 32)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setStyleSheet(f"""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 {COLORS['accent']}, stop:1 #FF3D00);
            border-radius: 8px;
            font-size: 16px;
            color: #FFFFFF;
        """)
        brand_row_layout.addWidget(brand_icon)

        app_name = QLabel("Aereo Fleet")
        app_name.setStyleSheet(f"""
            font-size: 17px; font-weight: 800; color: {COLORS['text_primary']};
            background: transparent; letter-spacing: -0.3px;
        """)
        brand_row_layout.addWidget(app_name)
        brand_row_layout.addStretch()

        brand_row_widget = QWidget()
        brand_row_widget.setLayout(brand_row_layout)
        brand_row_widget.setStyleSheet("background: transparent;")
        brand_layout.addWidget(brand_row_widget)

        app_sub = QLabel("BATTERY SOH MANAGER")
        app_sub.setStyleSheet(f"""
            font-size: 9px; font-weight: 700;
            color: {COLORS['text_disabled']};
            letter-spacing: 1.8px;
            background: transparent;
        """)
        layout.addWidget(brand)

        # Separator
        sep = QWidget()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {COLORS['border']};")
        layout.addWidget(sep)

        # Navigation buttons
        layout.addSpacing(8)
        self.nav_buttons: list[NavButton] = []

        nav_items = [
            ("Dashboard",       "📊"),
            ("Battery Registry","🔋"),
            ("Analyse SOH",     "🔬"),
            ("Maintenance",     "🔧"),
            ("Reports",         "📄"),
            ("Settings",        "⚙"),
        ]

        for label, icon in nav_items:
            btn = NavButton(label, icon)
            layout.addWidget(btn)
            self.nav_buttons.append(btn)

        layout.addStretch()

        # Version + DB status footer
        version_label = QLabel("v2.1.0  ·  bq40z80 EVM")
        version_label.setStyleSheet(f"""
            font-size: 10px; font-weight: 600;
            color: {COLORS['text_disabled']};
            background: transparent; padding: 12px 20px 4px;
        """)
        layout.addWidget(version_label)


# ─── Main Window ──────────────────────────────────────────────────────────

class FleetManagerApp(QMainWindow):
    """Main application window for the Battery Fleet Manager."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Aereo Battery Fleet Manager")
        self.setMinimumSize(1200, 750)
        self.resize(1400, 850)

        # Database
        self.db = FleetDatabase()

        # Central widget
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        self.sidebar = Sidebar()
        main_layout.addWidget(self.sidebar)

        # Content stack
        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, stretch=1)

        # Create tabs
        self.dashboard = DashboardTab(self.db)
        self.registry = RegistryTab(self.db)
        self.analyse = AnalyseTab(self.db)
        self.maintenance = MaintenanceTab(self.db)
        self.reports = ReportsTab(self.db)
        self.settings = SettingsTab(self.db)

        self.stack.addWidget(self.dashboard)
        self.stack.addWidget(self.registry)
        self.stack.addWidget(self.analyse)
        self.stack.addWidget(self.maintenance)
        self.stack.addWidget(self.reports)
        self.stack.addWidget(self.settings)

        # Connect navigation
        for i, btn in enumerate(self.sidebar.nav_buttons):
            btn.clicked.connect(lambda checked, idx=i: self._navigate(idx))

        # Connect analysis complete signal
        self.analyse.analysis_complete.connect(self._on_data_changed)
        self.registry.add_btn.clicked.connect(self._add_battery_dialog)

        # Status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready")

        # Start on dashboard
        self._navigate(0)

        # Initial data refresh
        QTimer.singleShot(100, self._refresh_all)

        # First-launch: prompt to import Excel if database is empty
        QTimer.singleShot(400, self._check_first_launch)

    def _navigate(self, index: int):
        """Switch to the tab at the given index."""
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.sidebar.nav_buttons):
            btn.set_active(i == index)

        # Refresh the target tab
        tab = self.stack.widget(index)
        if hasattr(tab, "refresh"):
            tab.refresh()

    def _check_first_launch(self):
        """On first launch (empty database), guide user to import the shared Excel."""
        is_first = self.db.count_batteries() == 0
        never_imported = self.db.get_setting("last_import_ts", "") == ""

        if is_first and never_imported:
            reply = QMessageBox.question(
                self,
                "Welcome to Aereo Fleet Manager",
                "Your local database is empty.\n\n"
                "If your team already has fleet data stored in the shared OneDrive folder, "
                "you should import it now to get the latest battery records.\n\n"
                "Would you like to import the fleet Excel file now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._navigate(5)  # Go to Settings tab
                self.settings._import_excel()

    def _on_data_changed(self):
        """Called when new data is added (e.g. SOH test saved)."""
        self.status_bar.showMessage("Data updated", 3000)

    def _refresh_all(self):
        """Refresh all tabs."""
        self.dashboard.refresh()

    def _add_battery_dialog(self):
        """Show dialog to add a new battery."""
        from PyQt6.QtWidgets import QDialog, QFormLayout, QDialogButtonBox, QLineEdit, QComboBox

        dialog = QDialog(self)
        dialog.setWindowTitle("Add New Battery")
        dialog.setMinimumWidth(400)
        dialog.setStyleSheet(f"background-color: {COLORS['bg_primary']};")

        form = QFormLayout(dialog)
        form.setSpacing(12)
        form.setContentsMargins(20, 20, 20, 20)

        id_input = QLineEdit()
        id_input.setPlaceholderText("e.g. EXL120122, BAT-007")
        form.addRow("Battery ID:", id_input)

        nick_input = QLineEdit()
        nick_input.setPlaceholderText("Optional friendly name")
        form.addRow("Nickname:", nick_input)

        pack_input = QComboBox()
        pack_input.addItems(["P42A 6s3p", "P42A 6s2p", "P42A 6s4p", "Custom"])
        pack_input.setEditable(True)
        form.addRow("Pack Type:", pack_input)

        loc_input = QLineEdit()
        loc_input.setPlaceholderText("e.g. Warehouse A, Field Kit 3")
        form.addRow("Location:", loc_input)

        assign_input = QLineEdit()
        assign_input.setPlaceholderText("e.g. Drone-01, Operator name")
        form.addRow("Assigned To:", assign_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            bid = id_input.text().strip()
            if not bid:
                QMessageBox.warning(self, "Error", "Battery ID cannot be empty.")
                return

            if self.db.battery_exists(bid):
                QMessageBox.warning(self, "Duplicate", f"Battery {bid} already exists.")
                return

            self.db.add_battery(
                bid,
                nickname=nick_input.text().strip(),
                pack_type=pack_input.currentText(),
                location=loc_input.text().strip(),
                assigned_to=assign_input.text().strip(),
            )
            self.status_bar.showMessage(f"Battery {bid} added", 3000)
            self.registry.refresh()

    def closeEvent(self, event):
        self.db.close()
        event.accept()


# ─── Entry Point ──────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(GLOBAL_STYLE)

    # Set default font — prefer Albert Sans, fall back to Segoe UI
    font = QFont("Albert Sans", 13)
    if not font.exactMatch():
        font = QFont("Segoe UI", 13)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    font.setWeight(QFont.Weight.Normal)
    app.setFont(font)

    window = FleetManagerApp()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
