"""
analyse.py — Analyse tab for running SOH tests.

Handles battery ID entry, CSV upload, duplicate detection, and results display.
Integrates with soh_engine.py (no algorithm changes).
"""

from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path

from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal

from ui.theme import COLORS, soh_color
from ui.widgets import Card, KPICard, SectionHeader, SOHBar


class AnalysisWorker(QThread):
    """Background worker for running SOH analysis."""
    finished = pyqtSignal(object, str)  # (SOHResult or None, error_message)
    progress = pyqtSignal(str)

    def __init__(self, csv_path: str):
        super().__init__()
        self.csv_path = csv_path

    def run(self):
        try:
            self.progress.emit("Loading CSV...")
            from csv_parser import load
            df = load(self.csv_path)

            self.progress.emit("Running SOH analysis...")
            from soh_engine import analyse
            result = analyse(df)

            self.finished.emit(result, "")
        except Exception as e:
            self.finished.emit(None, f"{type(e).__name__}: {e}\n{traceback.format_exc()}")


class AnalyseTab(QWidget):
    """Tab for analyzing battery SOH from CSV discharge data."""

    analysis_complete = pyqtSignal()  # Emitted when a test is saved

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self._worker = None
        self._last_result = None
        self._build_ui()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(16)

        # Header
        title = QLabel("SOH Analysis")
        title.setStyleSheet(f"font-size: 22px; font-weight: 700; color: {COLORS['text_primary']}; background: transparent;")
        main_layout.addWidget(title)
        subtitle = QLabel("Upload a discharge CSV to measure battery state of health")
        subtitle.setStyleSheet(f"font-size: 13px; color: {COLORS['text_secondary']}; background: transparent;")
        main_layout.addWidget(subtitle)

        # ── Input Section ─────────────────────────────────────────────
        input_card = Card()
        input_lay = input_card.get_layout()

        # Battery ID row
        id_row = QHBoxLayout()
        id_label = QLabel("Battery ID:")
        id_label.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {COLORS['text_primary']}; background: transparent;")
        id_label.setFixedWidth(90)
        id_row.addWidget(id_label)

        self.battery_id_input = QLineEdit()
        self.battery_id_input.setPlaceholderText("e.g. EXL120122, BAT-007")
        self.battery_id_input.setMaximumWidth(300)
        id_row.addWidget(self.battery_id_input)

        self._id_status = QLabel("")
        self._id_status.setStyleSheet(f"font-size: 11px; background: transparent;")
        id_row.addWidget(self._id_status)
        id_row.addStretch()
        input_lay.addLayout(id_row)

        self.battery_id_input.textChanged.connect(self._check_battery_id)

        # Operator row
        op_row = QHBoxLayout()
        op_label = QLabel("Operator:")
        op_label.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {COLORS['text_primary']}; background: transparent;")
        op_label.setFixedWidth(90)
        op_row.addWidget(op_label)

        self.operator_input = QLineEdit()
        self.operator_input.setPlaceholderText("Your name (optional)")
        self.operator_input.setMaximumWidth(300)
        op_row.addWidget(self.operator_input)
        op_row.addStretch()
        input_lay.addLayout(op_row)

        # File row
        file_row = QHBoxLayout()
        file_label = QLabel("CSV File:")
        file_label.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {COLORS['text_primary']}; background: transparent;")
        file_label.setFixedWidth(90)
        file_row.addWidget(file_label)

        self.file_path_input = QLineEdit()
        self.file_path_input.setReadOnly(True)
        self.file_path_input.setPlaceholderText("Select a discharge CSV file...")
        file_row.addWidget(self.file_path_input, stretch=1)

        self.browse_btn = QPushButton("Browse")
        self.browse_btn.setProperty("class", "secondary")
        self.browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self.browse_btn)
        input_lay.addLayout(file_row)

        # Action row
        action_row = QHBoxLayout()
        action_row.addStretch()

        self.analyse_btn = QPushButton("Analyse SOH")
        self.analyse_btn.setMinimumWidth(180)
        self.analyse_btn.setMinimumHeight(40)
        self.analyse_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['accent']};
                color: #ffffff;
                border: none;
                border-radius: 8px;
                padding: 10px 28px;
                font-size: 14px;
                font-weight: 700;
            }}
            QPushButton:hover {{ background-color: {COLORS['accent_hover']}; }}
            QPushButton:disabled {{ background-color: {COLORS['bg_tertiary']}; color: {COLORS['text_disabled']}; }}
        """)
        self.analyse_btn.clicked.connect(self._start_analysis)
        action_row.addWidget(self.analyse_btn)

        input_lay.addLayout(action_row)

        # Progress
        self._progress_label = QLabel("")
        self._progress_label.setStyleSheet(f"font-size: 12px; color: {COLORS['text_secondary']}; background: transparent;")
        input_lay.addWidget(self._progress_label)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 0)  # indeterminate
        self._progress_bar.setVisible(False)
        input_lay.addWidget(self._progress_bar)

        main_layout.addWidget(input_card)

        # ── Results Section ───────────────────────────────────────────
        self._results_card = Card()
        self._results_card.setVisible(False)
        results_lay = self._results_card.get_layout()

        results_header = QHBoxLayout()
        results_lay.addWidget(SectionHeader("Analysis Results"))

        # KPI row
        self._kpi_row = QHBoxLayout()
        self._kpi_row.setSpacing(12)
        self.kpi_primary = KPICard("Primary SOH", "—")
        self.kpi_method = KPICard("Method", "—")
        self.kpi_capacity = KPICard("Measured Capacity", "—")
        self.kpi_rdc = KPICard("Cell Resistance", "—")
        self._kpi_row.addWidget(self.kpi_primary)
        self._kpi_row.addWidget(self.kpi_method)
        self._kpi_row.addWidget(self.kpi_capacity)
        self._kpi_row.addWidget(self.kpi_rdc)
        results_lay.addLayout(self._kpi_row)

        # Detailed results
        self._detail_group = QGroupBox("Detailed Measurements")
        detail_grid = QGridLayout(self._detail_group)
        detail_grid.setSpacing(8)

        self._result_labels = {}
        fields = [
            ("SOH (Coulomb Counting)", "soh_cc"),
            ("SOH (ΔSOC Method)", "soh_dsoc"),
            ("SOH (GPR ± σ)", "soh_reg"),
            ("OCV Start (V/cell)", "ocv_start"),
            ("OCV End (V/cell)", "ocv_end"),
            ("SOC Start", "soc_start"),
            ("SOC End", "soc_end"),
            ("ΔSOC", "dsoc"),
            ("Surge", "surge"),
            ("I Stable", "i_stable"),
            ("Imbalance", "imbalance"),
            ("Confidence", "confidence"),
            ("ICA Peak A (V)", "ica_peak_a"),
            ("ICA Peak B (V)", "ica_peak_b"),
            ("ICA A/B Ratio", "ica_ratio"),
        ]
        for i, (label, key) in enumerate(fields):
            r, c = divmod(i, 3)
            lbl = QLabel(label + ":")
            lbl.setStyleSheet(f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;")
            val = QLabel("—")
            val.setStyleSheet(f"font-size: 12px; font-weight: 500; color: {COLORS['text_primary']}; background: transparent;")
            detail_grid.addWidget(lbl, r * 2, c * 2)
            detail_grid.addWidget(val, r * 2 + 1, c * 2)
            self._result_labels[key] = val

        results_lay.addWidget(self._detail_group)

        # Notes
        self._notes_label = QLabel("")
        self._notes_label.setWordWrap(True)
        self._notes_label.setStyleSheet(f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent; padding: 8px;")
        results_lay.addWidget(self._notes_label)

        # Save button
        save_row = QHBoxLayout()
        save_row.addStretch()
        self.save_btn = QPushButton("Save to Database")
        self.save_btn.setProperty("class", "success")
        self.save_btn.setMinimumWidth(180)
        self.save_btn.clicked.connect(self._save_result)
        self.save_btn.setEnabled(False)
        save_row.addWidget(self.save_btn)
        results_lay.addLayout(save_row)

        main_layout.addWidget(self._results_card)
        main_layout.addStretch()

    def _check_battery_id(self, text: str):
        bid = text.strip()
        if not bid:
            self._id_status.setText("")
            return
        if self.db.battery_exists(bid):
            latest = self.db.get_latest_soh(bid)
            if latest and latest.get("soh_primary_pct"):
                soh = latest["soh_primary_pct"]
                self._id_status.setText(f"Existing battery — current SOH: {soh:.1f}%")
                self._id_status.setStyleSheet(f"font-size: 11px; color: {COLORS['yellow']}; background: transparent;")
            else:
                self._id_status.setText("Existing battery — no SOH data yet")
                self._id_status.setStyleSheet(f"font-size: 11px; color: {COLORS['accent']}; background: transparent;")
        else:
            self._id_status.setText("New battery — will be registered")
            self._id_status.setStyleSheet(f"font-size: 11px; color: {COLORS['green']}; background: transparent;")

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Discharge CSV",
            str(Path.home()),
            "CSV Files (*.csv);;Excel Files (*.xlsx *.xls);;All Files (*)",
        )
        if path:
            self.file_path_input.setText(path)

    def _start_analysis(self):
        csv_path = self.file_path_input.text().strip()
        if not csv_path:
            QMessageBox.warning(self, "No File", "Please select a CSV file first.")
            return

        bid = self.battery_id_input.text().strip()
        if not bid:
            QMessageBox.warning(self, "No Battery ID", "Please enter a battery ID.")
            return

        self.analyse_btn.setEnabled(False)
        self._progress_bar.setVisible(True)
        self._progress_label.setText("Starting analysis...")
        self._results_card.setVisible(False)

        self._worker = AnalysisWorker(csv_path)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_analysis_done)
        self._worker.start()

    def _on_progress(self, msg: str):
        self._progress_label.setText(msg)

    def _on_analysis_done(self, result, error: str):
        self.analyse_btn.setEnabled(True)
        self._progress_bar.setVisible(False)

        if error:
            self._progress_label.setText(f"Error: {error.splitlines()[0]}")
            QMessageBox.critical(self, "Analysis Failed", error)
            return

        self._last_result = result
        self._progress_label.setText("Analysis complete")
        self._display_results(result)
        self._results_card.setVisible(True)
        self.save_btn.setEnabled(True)

    def _display_results(self, r):
        """Display SOHResult in the results card."""
        # Primary SOH selection priority:
        # 1. CC (Coulomb Counting)  — full discharge only, gold standard
        # 2. ΔSOC                   — validated ±1-2% when end OCV below plateau
        # 3. IDW/GPR                — fallback when no post-discharge rest available
        primary_soh = None
        method = "—"

        if r.SOH_cc_pct is not None:
            primary_soh = r.SOH_cc_pct
            method = "Coulomb Counting"
        elif r.SOH_delta_soc_pct is not None:
            primary_soh = r.SOH_delta_soc_pct
            method = "ΔSOC"
        elif r.SOH_window_pct is not None:
            primary_soh = r.SOH_window_pct
            method = "IDW (regression)"

        if primary_soh is not None:
            self.kpi_primary.set_value(f"{primary_soh:.1f}%", soh_color(primary_soh))
        else:
            self.kpi_primary.set_value("—")

        self.kpi_method.set_value(method)

        if r.Q_measured_mAh is not None:
            self.kpi_capacity.set_value(f"{r.Q_measured_mAh:.0f} mAh")
        else:
            self.kpi_capacity.set_value("—")

        if r.R_dc_cell_mOhm is not None:
            self.kpi_rdc.set_value(f"{r.R_dc_cell_mOhm:.1f} mΩ")
        else:
            self.kpi_rdc.set_value("—")

        # Detail labels
        def fmt(v, suffix="", decimals=1):
            if v is None:
                return "—"
            return f"{v:.{decimals}f}{suffix}"

        self._result_labels["soh_cc"].setText(fmt(r.SOH_cc_pct, "%"))
        self._result_labels["soh_dsoc"].setText(fmt(r.SOH_delta_soc_pct, "%"))
        gpr_std = getattr(r, 'window_std', None)
        if r.SOH_window_pct is not None and gpr_std is not None:
            self._result_labels["soh_reg"].setText(f"{r.SOH_window_pct:.1f} ± {gpr_std:.1f}%")
        else:
            self._result_labels["soh_reg"].setText(fmt(r.SOH_window_pct, "%"))
        self._result_labels["ocv_start"].setText(fmt(r.V_ocv_cell, " V", 3))
        self._result_labels["ocv_end"].setText(fmt(r.V_ocv_end_cell, " V", 3) if hasattr(r, 'V_ocv_end_cell') else "—")
        self._result_labels["soc_start"].setText(fmt(r.soc_start_pct, "%") if hasattr(r, 'soc_start_pct') else "—")
        self._result_labels["soc_end"].setText(fmt(r.soc_end_pct, "%") if hasattr(r, 'soc_end_pct') else "—")
        self._result_labels["dsoc"].setText(fmt(r.delta_soc_pct, "%") if hasattr(r, 'delta_soc_pct') else "—")
        self._result_labels["surge"].setText(fmt(r.surge_mV, " mV", 0))
        self._result_labels["i_stable"].setText(fmt(r.I_stable_A, " A"))
        self._result_labels["imbalance"].setText(fmt(r.max_imbalance_mV, " mV", 0))
        conf_text = r.window_confidence
        if primary_soh == r.SOH_delta_soc_pct and r.SOH_delta_soc_pct is not None:
            conf_text = "HIGH (ΔSOC)"
        self._result_labels["confidence"].setText(conf_text)

        # ICA fields — only populated on full-discharge logs
        ica = getattr(r, "ica_result", None)
        if ica is not None and ica.peak_a_v is not None:
            self._result_labels["ica_peak_a"].setText(
                f"{ica.peak_a_v:.3f} V  ({ica.peak_a_amp:.0f} mAh/V)"
            )
        else:
            self._result_labels["ica_peak_a"].setText("— (full discharge only)")
        if ica is not None and ica.peak_b_v is not None:
            self._result_labels["ica_peak_b"].setText(
                f"{ica.peak_b_v:.3f} V  ({ica.peak_b_amp:.0f} mAh/V)"
            )
        else:
            self._result_labels["ica_peak_b"].setText("—")
        if ica is not None and ica.peak_ratio is not None:
            self._result_labels["ica_ratio"].setText(f"{ica.peak_ratio:.2f}")
        else:
            self._result_labels["ica_ratio"].setText("—")

        # Notes
        notes = r.notes if r.notes else []
        if notes:
            self._notes_label.setText("Notes: " + " | ".join(notes))
        else:
            self._notes_label.setText("")

    def _save_result(self):
        bid = self.battery_id_input.text().strip()
        if not bid:
            QMessageBox.warning(self, "No Battery ID", "Please enter a battery ID.")
            return

        r = self._last_result
        if r is None:
            return

        # Check for existing battery with data
        if self.db.battery_exists(bid):
            latest = self.db.get_latest_soh(bid)
            if latest and latest.get("soh_primary_pct"):
                reply = QMessageBox.question(
                    self, "Battery Already Has SOH Data",
                    f"Battery {bid} already has SOH data "
                    f"(last: {latest['soh_primary_pct']:.1f}% on {latest['test_date'][:10]}).\n\n"
                    "Do you want to add this new result?\n"
                    "The previous data will be kept as history.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
        else:
            # Register new battery
            self.db.add_battery(bid)

        # Determine primary SOH and method (ΔSOC preferred over regression)
        primary_soh = None
        method = ""
        if r.SOH_cc_pct is not None:
            primary_soh = r.SOH_cc_pct
            method = "coulomb_counting"
        elif r.SOH_delta_soc_pct is not None:
            primary_soh = r.SOH_delta_soc_pct
            method = "delta_soc"
        elif r.SOH_window_pct is not None:
            primary_soh = r.SOH_window_pct
            method = "idw_regression"

        csv_path = self.file_path_input.text().strip()
        result_dict = {
            "test_date": datetime.now().isoformat(),
            "csv_filename": Path(csv_path).name if csv_path else "",
            "csv_path": csv_path,
            "soh_primary_pct": primary_soh,
            "soh_method": method,
            "soh_cc_pct": r.SOH_cc_pct,
            "soh_delta_soc_pct": getattr(r, "SOH_delta_soc_pct", None),
            "soh_regression_pct": r.SOH_window_pct,
            "q_measured_mAh": r.Q_measured_mAh,
            "v_ocv_cell": r.V_ocv_cell,
            "v_ocv_end_cell": getattr(r, "V_ocv_end_cell", None),
            "r_dc_cell_mOhm": r.R_dc_cell_mOhm,
            "surge_mV": r.surge_mV,
            "i_stable_A": r.I_stable_A,
            "soc_start_pct": getattr(r, "soc_start_pct", None),
            "soc_end_pct": getattr(r, "soc_end_pct", None),
            "delta_soc_pct": getattr(r, "delta_soc_pct", None),
            "cell_voltages": r.cell_voltages_start,
            "max_imbalance_mV": r.max_imbalance_mV,
            "window_confidence": r.window_confidence,
            "notes": r.notes,
            "operator": self.operator_input.text().strip(),
        }

        test_id = self.db.add_soh_test(bid, result_dict)

        QMessageBox.information(
            self, "Saved",
            f"SOH test saved for {bid}\n"
            f"Test ID: {test_id}\n"
            f"SOH: {primary_soh:.1f}% ({method})" if primary_soh else f"SOH test saved for {bid}",
        )
        self.save_btn.setEnabled(False)
        self.analysis_complete.emit()
