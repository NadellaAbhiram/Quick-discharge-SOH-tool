"""
settings.py — Settings tab: Excel-based shared data sync, alert thresholds, data management.

Workflow:
  1. Download AereoFleet_BatteryDatabase.xlsx from OneDrive
  2. Import Fleet Excel  (always accessible — no PIN required)
  3. Use the app normally
  4. Export Fleet Excel  (always accessible — no PIN required)
  5. Upload Excel back to OneDrive, replacing the old file

Advanced settings (thresholds, data management) are PIN-protected.
Default PIN: 1234
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont

from ui.theme import COLORS
from ui.widgets import Card, SectionHeader


# ── Helpers ────────────────────────────────────────────────────────────────

def _hash_pin(pin: str) -> str:
    return hashlib.sha256(pin.encode()).hexdigest()

DEFAULT_PIN_HASH = _hash_pin("1234")


# ── Background workers ─────────────────────────────────────────────────────

class ExcelImportWorker(QThread):
    finished = pyqtSignal(dict)
    error    = pyqtSignal(str)

    def __init__(self, db, path):
        super().__init__()
        self.db   = db
        self.path = path

    def run(self):
        try:
            self.finished.emit(self.db.import_from_excel(self.path))
        except Exception as e:
            self.error.emit(str(e))


class ExcelExportWorker(QThread):
    finished = pyqtSignal(dict)
    error    = pyqtSignal(str)

    def __init__(self, db, path):
        super().__init__()
        self.db   = db
        self.path = path

    def run(self):
        try:
            self.finished.emit(self.db.export_to_excel(self.path))
        except Exception as e:
            self.error.emit(str(e))


# ── PIN Dialog ─────────────────────────────────────────────────────────────

class PinDialog(QDialog):
    """Modal dialog that asks for the settings PIN."""

    def __init__(self, title: str = "Enter PIN", prompt: str = "Enter settings PIN:", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedWidth(340)
        self.setModal(True)
        self.setStyleSheet(f"background-color: {COLORS['bg_tertiary']};")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(14)

        # Icon + title row
        title_row = QHBoxLayout()
        icon_lbl = QLabel("🔐")
        icon_lbl.setStyleSheet("font-size: 28px; background: transparent;")
        title_row.addWidget(icon_lbl)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"font-size: 16px; font-weight: 800; color: {COLORS['text_primary']};"
            f"background: transparent;"
        )
        title_row.addWidget(title_lbl)
        title_row.addStretch()
        layout.addLayout(title_row)

        # Prompt
        prompt_lbl = QLabel(prompt)
        prompt_lbl.setStyleSheet(
            f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;"
        )
        layout.addWidget(prompt_lbl)

        # PIN input
        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin_input.setPlaceholderText("••••")
        self.pin_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_input.setFixedHeight(44)
        self.pin_input.setStyleSheet(
            f"background: {COLORS['bg_input']}; color: {COLORS['text_primary']};"
            f"border: 1px solid {COLORS['border_light']}; border-radius: 8px;"
            f"font-size: 22px; font-weight: 700; letter-spacing: 6px;"
            f"padding: 0 12px;"
        )
        self.pin_input.returnPressed.connect(self.accept)
        layout.addWidget(self.pin_input)

        # Error label (hidden until needed)
        self._error_lbl = QLabel("")
        self._error_lbl.setStyleSheet(
            f"font-size: 11px; color: {COLORS['red']}; background: transparent;"
        )
        self._error_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._error_lbl)

        # Buttons
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("Unlock")
        btns.button(QDialogButtonBox.StandardButton.Ok).setStyleSheet(
            f"background: {COLORS['accent']}; color: white; border-radius: 6px;"
            f"padding: 8px 20px; font-weight: 700;"
        )
        btns.button(QDialogButtonBox.StandardButton.Cancel).setStyleSheet(
            f"background: {COLORS['bg_input']}; color: {COLORS['text_secondary']};"
            f"border: 1px solid {COLORS['border_light']}; border-radius: 6px;"
            f"padding: 8px 20px; font-weight: 600;"
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def pin(self) -> str:
        return self.pin_input.text()

    def show_error(self, msg: str):
        self._error_lbl.setText(msg)
        self.pin_input.clear()
        self.pin_input.setFocus()
        self.pin_input.setStyleSheet(
            f"background: {COLORS['bg_input']}; color: {COLORS['text_primary']};"
            f"border: 1px solid {COLORS['red']}; border-radius: 8px;"
            f"font-size: 22px; font-weight: 700; letter-spacing: 6px;"
            f"padding: 0 12px;"
        )


class ChangePinDialog(QDialog):
    """Dialog for changing the settings PIN."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change Settings PIN")
        self.setFixedWidth(360)
        self.setModal(True)
        self.setStyleSheet(f"background-color: {COLORS['bg_tertiary']};")

        layout = QFormLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(14)

        def _pin_field(ph: str) -> QLineEdit:
            f = QLineEdit()
            f.setEchoMode(QLineEdit.EchoMode.Password)
            f.setPlaceholderText(ph)
            f.setFixedHeight(38)
            f.setStyleSheet(
                f"background: {COLORS['bg_input']}; color: {COLORS['text_primary']};"
                f"border: 1px solid {COLORS['border_light']}; border-radius: 6px;"
                f"font-size: 16px; letter-spacing: 4px; padding: 0 10px;"
            )
            return f

        self.current = _pin_field("Current PIN")
        self.new_pin = _pin_field("New PIN")
        self.confirm = _pin_field("Confirm new PIN")

        layout.addRow("Current PIN:", self.current)
        layout.addRow("New PIN:", self.new_pin)
        layout.addRow("Confirm:", self.confirm)

        self._err = QLabel("")
        self._err.setStyleSheet(f"color: {COLORS['red']}; font-size: 11px;")
        layout.addRow(self._err)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addRow(btns)

    def values(self):
        return self.current.text(), self.new_pin.text(), self.confirm.text()

    def show_error(self, msg: str):
        self._err.setText(msg)


# ── Settings Tab ──────────────────────────────────────────────────────────


class SettingsTab(QWidget):
    """Application settings: shared Excel data sync and preferences."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._locked          = True
        self._import_worker   = None
        self._export_worker   = None
        self._locked_widgets: list[QWidget] = []  # widgets disabled when locked
        self._build_ui()
        self._load_settings()

    # ── UI construction ────────────────────────────────────────────────────

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(16)

        # Page header
        hdr_row = QHBoxLayout()
        title = QLabel("Settings")
        title.setStyleSheet(
            f"font-size: 22px; font-weight: 800; "
            f"color: {COLORS['text_primary']}; background: transparent;"
        )
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        main_layout.addLayout(hdr_row)

        # ── Lock Banner ────────────────────────────────────────────────
        self._lock_bar = QFrame()
        self._lock_bar.setFixedHeight(52)
        self._lock_bar_layout = QHBoxLayout(self._lock_bar)
        self._lock_bar_layout.setContentsMargins(16, 0, 16, 0)
        self._lock_bar_layout.setSpacing(12)

        self._lock_icon  = QLabel("🔒")
        self._lock_icon.setStyleSheet("font-size: 18px; background: transparent;")
        self._lock_bar_layout.addWidget(self._lock_icon)

        self._lock_text = QLabel()
        self._lock_text.setStyleSheet(
            f"font-size: 13px; font-weight: 700; background: transparent;"
        )
        self._lock_bar_layout.addWidget(self._lock_text)

        self._lock_sub = QLabel()
        self._lock_sub.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;"
        )
        self._lock_bar_layout.addWidget(self._lock_sub)
        self._lock_bar_layout.addStretch()

        self._unlock_btn = QPushButton()
        self._unlock_btn.setFixedHeight(32)
        self._unlock_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._unlock_btn.clicked.connect(self._toggle_lock)
        self._lock_bar_layout.addWidget(self._unlock_btn)

        self._change_pin_btn = QPushButton("Change PIN")
        self._change_pin_btn.setFixedHeight(32)
        self._change_pin_btn.setProperty("class", "secondary")
        self._change_pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._change_pin_btn.clicked.connect(self._change_pin)
        self._lock_bar_layout.addWidget(self._change_pin_btn)

        main_layout.addWidget(self._lock_bar)

        # ── Shared Data / Excel ────────────────────────────────────────
        sync_card = Card()
        sync_lay  = sync_card.get_layout()
        sync_lay.addWidget(SectionHeader("Shared Fleet Data (OneDrive)"))

        # How-it-works banner
        how_frame = QFrame()
        how_frame.setStyleSheet(
            f"background: {COLORS['bg_input']}; border-radius: 8px; "
            f"border: 1px solid {COLORS['accent']}33; padding: 0;"
        )
        how_lay = QVBoxLayout(how_frame)
        how_lay.setContentsMargins(14, 12, 14, 12)
        how_lay.setSpacing(6)

        steps_title = QLabel("How shared data works")
        steps_title.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {COLORS['accent']}; "
            f"background: transparent; border: none;"
        )
        how_lay.addWidget(steps_title)

        steps = [
            ("1", "Download", "Get AereoFleet_BatteryDatabase.xlsx from the shared OneDrive folder"),
            ("2", "Import",   "Click  Import Fleet Excel  below — no PIN required"),
            ("3", "Work",     "Analyse batteries, log maintenance, view the dashboard"),
            ("4", "Export",   "Click  Export Fleet Excel  below — no PIN required"),
            ("5", "Upload",   "Upload the exported file to OneDrive, replacing the previous version"),
        ]

        for num, action, desc in steps:
            row = QHBoxLayout()
            row.setSpacing(10)

            num_lbl = QLabel(num)
            num_lbl.setFixedSize(22, 22)
            num_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            num_lbl.setStyleSheet(
                f"background: {COLORS['accent']}; color: white; border-radius: 11px; "
                f"font-size: 11px; font-weight: 700; border: none;"
            )
            row.addWidget(num_lbl)

            action_lbl = QLabel(action)
            action_lbl.setFixedWidth(60)
            action_lbl.setStyleSheet(
                f"font-size: 12px; font-weight: 700; color: {COLORS['text_primary']}; "
                f"background: transparent; border: none;"
            )
            row.addWidget(action_lbl)

            desc_lbl = QLabel(desc)
            desc_lbl.setStyleSheet(
                f"font-size: 12px; color: {COLORS['text_secondary']}; "
                f"background: transparent; border: none;"
            )
            desc_lbl.setWordWrap(True)
            row.addWidget(desc_lbl, stretch=1)
            how_lay.addLayout(row)

        sync_lay.addWidget(how_frame)

        warn_lbl = QLabel(
            "⚠   Only one person should work in the app at a time. "
            "Always export & upload before handing off to a colleague."
        )
        warn_lbl.setWordWrap(True)
        warn_lbl.setStyleSheet(
            f"font-size: 12px; color: {COLORS['yellow']}; background: transparent; "
            f"padding: 6px 0 2px 0;"
        )
        sync_lay.addWidget(warn_lbl)

        # Import / Export buttons — ALWAYS unlocked
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.import_btn = QPushButton("⬇   Import Fleet Excel")
        self.import_btn.setFixedHeight(42)
        self.import_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background: {COLORS['accent']}; color: white; border-radius: 8px;"
            f"  font-size: 14px; font-weight: 700; padding: 0 20px; border: none;"
            f"}}"
            f"QPushButton:hover {{ background: {COLORS['accent_hover']}; }}"
            f"QPushButton:disabled {{ background: {COLORS['bg_input']};"
            f"  color: {COLORS['text_disabled']}; }}"
        )
        self.import_btn.clicked.connect(self._import_excel)
        btn_row.addWidget(self.import_btn)

        self.export_btn = QPushButton("⬆   Export Fleet Excel")
        self.export_btn.setFixedHeight(42)
        self.export_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background: {COLORS['green']}33; color: {COLORS['green']};"
            f"  border-radius: 8px; font-size: 14px; font-weight: 700;"
            f"  padding: 0 20px; border: 1px solid {COLORS['green']}55;"
            f"}}"
            f"QPushButton:hover {{ background: {COLORS['green']}55; }}"
            f"QPushButton:disabled {{ background: {COLORS['bg_input']};"
            f"  color: {COLORS['text_disabled']}; border: none; }}"
        )
        self.export_btn.clicked.connect(self._export_excel)
        btn_row.addWidget(self.export_btn)

        # "Always unlocked" badge
        always_lbl = QLabel("🔓  Always accessible")
        always_lbl.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {COLORS['green']};"
            f"background: {COLORS['green']}18; border: 1px solid {COLORS['green']}30;"
            f"border-radius: 10px; padding: 3px 10px;"
        )
        btn_row.addWidget(always_lbl)
        btn_row.addStretch()
        sync_lay.addLayout(btn_row)

        self._sync_status = QLabel("")
        self._sync_status.setStyleSheet(
            f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;"
        )
        sync_lay.addWidget(self._sync_status)

        ts_row = QHBoxLayout()
        self._last_import_lbl = QLabel("Last import: —")
        self._last_import_lbl.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_disabled']}; background: transparent;"
        )
        self._last_export_lbl = QLabel("Last export: —")
        self._last_export_lbl.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_disabled']}; background: transparent;"
        )
        ts_row.addWidget(self._last_import_lbl)
        ts_row.addSpacing(24)
        ts_row.addWidget(self._last_export_lbl)
        ts_row.addStretch()
        sync_lay.addLayout(ts_row)

        main_layout.addWidget(sync_card)

        # ── Alert Thresholds  (PIN-locked) ─────────────────────────────
        thresh_card = Card()
        thresh_lay  = thresh_card.get_layout()
        thresh_lay.addWidget(SectionHeader("Alert Thresholds"))

        thresh_desc = QLabel("Configure when automatic alerts are generated after SOH tests.")
        thresh_desc.setWordWrap(True)
        thresh_desc.setStyleSheet(
            f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;"
        )
        thresh_lay.addWidget(thresh_desc)

        thresholds = [
            ("SOH Critical — schedule retirement", "soh_critical",  60),
            ("SOH Low — limit missions only",       "soh_low",       70),
            ("SOH Warning — monitor closely",       "soh_warning",   80),
            ("Max Resistance (mΩ/cell)",             "max_rdc",       50),
            ("Max Cell Imbalance (mV)",              "max_imbalance", 50),
        ]

        self._thresh_inputs: dict[str, QSpinBox] = {}
        for label, key, default in thresholds:
            row = QHBoxLayout()
            lbl = QLabel(label + ":")
            lbl.setFixedWidth(270)
            lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            row.addWidget(lbl)
            spin = QSpinBox()
            spin.setRange(0, 500)
            spin.setValue(default)
            spin.setFixedWidth(80)
            row.addWidget(spin)
            row.addStretch()
            thresh_lay.addLayout(row)
            self._thresh_inputs[key] = spin
            self._locked_widgets.append(spin)

        main_layout.addWidget(thresh_card)
        self._locked_widgets.append(thresh_card)

        # ── Data Management  (PIN-locked) ──────────────────────────────
        data_card = Card()
        data_lay  = data_card.get_layout()
        data_lay.addWidget(SectionHeader("Data Management"))

        data_row = QHBoxLayout()

        self.create_template_btn = QPushButton("Create Blank Excel Template")
        self.create_template_btn.setProperty("class", "secondary")
        self.create_template_btn.setToolTip(
            "Create a fresh empty Excel file for a new fleet."
        )
        self.create_template_btn.clicked.connect(self._create_template)
        data_row.addWidget(self.create_template_btn)

        self.import_json_btn = QPushButton("Import Legacy JSON")
        self.import_json_btn.setProperty("class", "secondary")
        self.import_json_btn.setToolTip("Import from an older JSON fleet export.")
        self.import_json_btn.clicked.connect(self._import_json)
        data_row.addWidget(self.import_json_btn)

        data_row.addStretch()

        self._db_path_label = QLabel(f"Database: {self.db.db_path}")
        self._db_path_label.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_disabled']}; background: transparent;"
        )
        data_row.addWidget(self._db_path_label)
        data_lay.addLayout(data_row)
        main_layout.addWidget(data_card)

        self._locked_widgets.append(data_card)
        self._locked_widgets.append(self.create_template_btn)
        self._locked_widgets.append(self.import_json_btn)

        # ── Save  (PIN-locked) ─────────────────────────────────────────
        save_row = QHBoxLayout()
        save_row.addStretch()
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.clicked.connect(self._save_settings)
        save_row.addWidget(self.save_btn)
        main_layout.addLayout(save_row)
        self._locked_widgets.append(self.save_btn)

        main_layout.addStretch()

        # Apply initial locked state
        self._apply_lock_state()

    # ── Lock / Unlock ──────────────────────────────────────────────────────

    def _apply_lock_state(self):
        """Update all visuals and widget states to match _locked."""
        if self._locked:
            # Banner — locked style
            self._lock_bar.setStyleSheet(
                f"background: {COLORS['red_bg']}; border-radius: 8px;"
                f"border: 1px solid {COLORS['red']}30;"
            )
            self._lock_icon.setText("🔒")
            self._lock_text.setText("Advanced Settings Locked")
            self._lock_text.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {COLORS['red']};"
                f"background: transparent;"
            )
            self._lock_sub.setText("Import and Export Excel are always available below")
            self._unlock_btn.setText("🔓  Unlock")
            self._unlock_btn.setStyleSheet(
                f"QPushButton {{ background: {COLORS['accent']}; color: white;"
                f"  border-radius: 6px; padding: 0 14px; font-weight: 700; font-size: 12px; }}"
                f"QPushButton:hover {{ background: {COLORS['accent_hover']}; }}"
            )
            self._change_pin_btn.hide()

            # Disable & visually dim locked widgets
            for w in self._locked_widgets:
                w.setEnabled(False)
                w.setStyleSheet(w.styleSheet() + f" opacity: 0.4;")
                w.setToolTip("🔒  Unlock settings to edit this")

        else:
            # Banner — unlocked style
            self._lock_bar.setStyleSheet(
                f"background: {COLORS['green_bg']}; border-radius: 8px;"
                f"border: 1px solid {COLORS['green']}30;"
            )
            self._lock_icon.setText("🔓")
            self._lock_text.setText("Advanced Settings Unlocked")
            self._lock_text.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {COLORS['green']};"
                f"background: transparent;"
            )
            self._lock_sub.setText("All settings are editable — lock when done")
            self._unlock_btn.setText("🔒  Lock")
            self._unlock_btn.setStyleSheet(
                f"QPushButton {{ background: {COLORS['bg_input']}; color: {COLORS['text_secondary']};"
                f"  border: 1px solid {COLORS['border_light']}; border-radius: 6px;"
                f"  padding: 0 14px; font-weight: 700; font-size: 12px; }}"
                f"QPushButton:hover {{ background: {COLORS['bg_hover']}; }}"
            )
            self._change_pin_btn.show()

            # Re-enable locked widgets
            for w in self._locked_widgets:
                w.setEnabled(True)
                w.setToolTip("")

    def _toggle_lock(self):
        if self._locked:
            self._prompt_unlock()
        else:
            self._locked = True
            self._apply_lock_state()

    def _prompt_unlock(self):
        """Show PIN dialog; unlock on correct entry."""
        stored_hash = self.db.get_setting("settings_pin_hash", DEFAULT_PIN_HASH)
        dlg = PinDialog("Unlock Settings", "Enter your settings PIN to continue:", self)

        while True:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return                               # user cancelled
            entered = dlg.pin().strip()
            if not entered:
                dlg.show_error("PIN cannot be empty.")
                continue
            if _hash_pin(entered) == stored_hash:
                self._locked = False
                self._apply_lock_state()
                return
            else:
                dlg.show_error("Incorrect PIN — try again.")

    def _change_pin(self):
        """Allow changing the PIN while unlocked."""
        stored_hash = self.db.get_setting("settings_pin_hash", DEFAULT_PIN_HASH)
        dlg = ChangePinDialog(self)

        while True:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            current, new_pin, confirm = dlg.values()

            if _hash_pin(current) != stored_hash:
                dlg.show_error("Current PIN is incorrect.")
                continue
            if len(new_pin) < 4:
                dlg.show_error("New PIN must be at least 4 characters.")
                continue
            if new_pin != confirm:
                dlg.show_error("New PIN and confirmation do not match.")
                continue

            self.db.set_setting("settings_pin_hash", _hash_pin(new_pin))
            QMessageBox.information(self, "PIN Changed", "Settings PIN updated successfully.")
            return

    # ── Settings persistence ───────────────────────────────────────────────

    def _load_settings(self):
        for key, spin in self._thresh_inputs.items():
            val = self.db.get_setting(f"thresh_{key}", "")
            if val:
                try:
                    spin.setValue(int(val))
                except ValueError:
                    pass

        last_import = self.db.get_setting("last_import_ts", "")
        last_export = self.db.get_setting("last_export_ts", "")
        if last_import:
            self._last_import_lbl.setText(f"Last import: {last_import}")
        if last_export:
            self._last_export_lbl.setText(f"Last export: {last_export}")

    def _save_settings(self):
        for key, spin in self._thresh_inputs.items():
            self.db.set_setting(f"thresh_{key}", str(spin.value()))
        QMessageBox.information(self, "Saved", "Settings saved successfully.")

    def refresh(self):
        self._load_settings()

    # ── Excel Import ───────────────────────────────────────────────────────

    def _import_excel(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Fleet Excel File",
            str(Path.home() / "Downloads"),
            "Excel Files (*.xlsx *.xlsm)"
        )
        if not path:
            return

        self.import_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self._set_status("Importing fleet data from Excel…", COLORS["accent"])

        self._import_worker = ExcelImportWorker(self.db, path)
        self._import_worker.finished.connect(self._on_import_done)
        self._import_worker.error.connect(self._on_import_error)
        self._import_worker.start()

    def _on_import_done(self, result: dict):
        self.import_btn.setEnabled(True)
        self.export_btn.setEnabled(True)

        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.db.set_setting("last_import_ts", ts)
        self._last_import_lbl.setText(f"Last import: {ts}")

        b  = result.get("imported_batteries", 0)
        t  = result.get("imported_tests", 0)
        m  = result.get("imported_maintenance", 0)
        sk = result.get("skipped", 0)

        self._set_status(
            f"✓  Import complete — {b} batteries, {t} SOH tests, {m} maintenance logs  "
            f"({sk} duplicate records skipped)",
            COLORS["green"]
        )
        QMessageBox.information(
            self, "Import Complete",
            f"Fleet data imported successfully!\n\n"
            f"  Batteries:            {b} new\n"
            f"  SOH Tests:            {t} new\n"
            f"  Maintenance Logs:     {m} new\n"
            f"  Skipped (duplicates): {sk}\n\n"
            f"The dashboard will refresh with the latest data."
        )

    def _on_import_error(self, msg: str):
        self.import_btn.setEnabled(True)
        self.export_btn.setEnabled(True)
        self._set_status("Import failed — see error dialog.", COLORS["red"])
        QMessageBox.critical(
            self, "Import Error",
            f"Could not import the Excel file:\n\n{msg}\n\n"
            f"Make sure you selected the correct AereoFleet_BatteryDatabase.xlsx file."
        )

    # ── Excel Export ───────────────────────────────────────────────────────

    def _export_excel(self):
        default_name = "AereoFleet_BatteryDatabase.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Fleet Excel",
            str(Path.home() / "Downloads" / default_name),
            "Excel Files (*.xlsx)"
        )
        if not path:
            return

        self.import_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self._set_status("Exporting fleet data to Excel…", COLORS["accent"])

        self._export_worker = ExcelExportWorker(self.db, path)
        self._export_worker.finished.connect(self._on_export_done)
        self._export_worker.error.connect(self._on_export_error)
        self._export_worker.start()

    def _on_export_done(self, result: dict):
        self.import_btn.setEnabled(True)
        self.export_btn.setEnabled(True)

        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.db.set_setting("last_export_ts", ts)
        self._last_export_lbl.setText(f"Last export: {ts}")

        b = result.get("batteries", 0)
        t = result.get("tests", 0)
        m = result.get("maintenance", 0)
        a = result.get("alerts", 0)
        p = result.get("path", "")

        self._set_status(
            f"✓  Export complete — {b} batteries, {t} SOH tests, {m} maintenance records",
            COLORS["green"]
        )
        QMessageBox.information(
            self, "Export Complete",
            f"Fleet data exported successfully!\n\n"
            f"  Batteries:        {b}\n"
            f"  SOH Tests:        {t}\n"
            f"  Maintenance Logs: {m}\n"
            f"  Alerts:           {a}\n\n"
            f"File saved to:\n{p}\n\n"
            f"Next step: Upload this file to the shared OneDrive folder,\n"
            f"replacing the previous AereoFleet_BatteryDatabase.xlsx"
        )

    def _on_export_error(self, msg: str):
        self.import_btn.setEnabled(True)
        self.export_btn.setEnabled(True)
        self._set_status("Export failed — see error dialog.", COLORS["red"])
        QMessageBox.critical(self, "Export Error", f"Could not export to Excel:\n\n{msg}")

    # ── Create blank template ──────────────────────────────────────────────

    def _create_template(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Blank Fleet Template",
            str(Path.home() / "Downloads" / "AereoFleet_BatteryDatabase.xlsx"),
            "Excel Files (*.xlsx)"
        )
        if not path:
            return
        try:
            self.db.export_to_excel(path)
            QMessageBox.information(
                self, "Template Created",
                f"Blank fleet template created at:\n{path}\n\n"
                f"Upload this file to the shared OneDrive folder so "
                f"your team can use it as the starting database."
            )
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))

    # ── Legacy JSON import ─────────────────────────────────────────────────

    def _import_json(self):
        import json as _json
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Legacy JSON", str(Path.home()), "JSON Files (*.json)"
        )
        if not path:
            return
        try:
            with open(path) as f:
                data = _json.load(f)
            self.db.import_fleet_json(data, merge=True)
            QMessageBox.information(self, "Imported", "Legacy fleet JSON imported successfully.")
        except Exception as e:
            QMessageBox.critical(self, "Import Error", str(e))

    # ── Helpers ────────────────────────────────────────────────────────────

    def _set_status(self, msg: str, color: str = ""):
        self._sync_status.setText(msg)
        if color:
            self._sync_status.setStyleSheet(
                f"font-size: 12px; color: {color}; background: transparent;"
            )
