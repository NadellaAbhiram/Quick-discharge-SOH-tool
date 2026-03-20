"""
main.py — CustomTkinter GUI for Battery SOH Estimator.

Single window with three tabs:
  1. Analyse — File upload, analysis, results display
  2. OneDrive Sync — Login and file upload
  3. Settings — App configuration
"""

from __future__ import annotations

import sys
import threading
import traceback
from pathlib import Path
from typing import Optional

import customtkinter as ctk
from tkinter import filedialog, messagebox
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import pandas as pd
import numpy as np

from csv_parser import load
from soh_engine import analyse
from report import save_reports
from config import APP_NAME, APP_VERSION, GUI_WIDTH, GUI_HEIGHT, THEME

# ─── Main Application ──────────────────────────────────────────────────────


class BatterySOHApp(ctk.CTk):
    """Main application window."""

    def __init__(self):
        super().__init__()

        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry(f"{GUI_WIDTH}x{GUI_HEIGHT}")
        ctk.set_appearance_mode(THEME)
        ctk.set_default_color_theme("blue")

        # State
        self.file_list: list[Path] = []
        self.results: dict = {}  # {file_path: SOHResult}
        self.current_df: Optional[pd.DataFrame] = None
        self.current_file: Optional[Path] = None

        # Create tabs
        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(fill="both", expand=True, padx=10, pady=10)

        self.analyse_tab = self.tabview.add("Analyse")
        self.sync_tab = self.tabview.add("OneDrive Sync")
        self.settings_tab = self.tabview.add("Settings")

        self.setup_analyse_tab()
        self.setup_sync_tab()
        self.setup_settings_tab()

    # ─── Analyse Tab ──────────────────────────────────────────────────────

    def setup_analyse_tab(self):
        """Set up the analysis tab."""
        tab = self.analyse_tab

        # File upload section
        upload_frame = ctk.CTkFrame(tab)
        upload_frame.pack(fill="x", padx=10, pady=10)

        ctk.CTkLabel(upload_frame, text="CSV Files", font=("Arial", 12, "bold")).pack(anchor="w")

        self.drop_label = ctk.CTkLabel(
            upload_frame,
            text="Drop CSV files here or click to browse",
            fg_color=("gray80", "gray25"),
            corner_radius=5,
            height=50,
        )
        self.drop_label.pack(fill="x", pady=5)
        self.drop_label.bind("<Button-1>", lambda _: self.browse_files())

        # File list
        list_frame = ctk.CTkFrame(upload_frame)
        list_frame.pack(fill="both", expand=True, pady=5)

        self.file_listbox = ctk.CTkTextbox(list_frame, height=80, width=400)
        self.file_listbox.pack(fill="both", expand=True)
        self.file_listbox.configure(state="disabled")

        # Control buttons
        control_frame = ctk.CTkFrame(tab)
        control_frame.pack(fill="x", padx=10, pady=10)

        self.analyse_btn = ctk.CTkButton(
            control_frame,
            text="Analyse All",
            command=self.analyse_all,
            height=35,
        )
        self.analyse_btn.pack(side="left", padx=5)

        ctk.CTkLabel(control_frame, text="Window:").pack(side="left", padx=5)
        self.window_var = ctk.CTkComboBox(
            control_frame,
            values=["10 min", "15 min", "20 min"],
            state="readonly",
        )
        self.window_var.set("15 min")
        self.window_var.pack(side="left", padx=5)

        # Results display
        results_label = ctk.CTkLabel(tab, text="Results", font=("Arial", 12, "bold"))
        results_label.pack(anchor="w", padx=10, pady=(20, 5))

        # Results table (using textbox for simplicity)
        self.results_text = ctk.CTkTextbox(tab, height=80, width=400)
        self.results_text.pack(fill="both", padx=10, pady=5)
        self.results_text.configure(state="disabled")

        # Matplotlib plot area
        plot_frame = ctk.CTkFrame(tab)
        plot_frame.pack(fill="both", expand=True, padx=10, pady=10)

        self.fig = Figure(figsize=(8, 4), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def browse_files(self):
        """Open file dialog to select CSV files."""
        files = filedialog.askopenfilenames(
            title="Select CSV discharge logs",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        for file in files:
            file_path = Path(file)
            if file_path not in self.file_list:
                self.file_list.append(file_path)
        self.update_file_list_display()

    def update_file_list_display(self):
        """Update the file list textbox."""
        self.file_listbox.configure(state="normal")
        self.file_listbox.delete("1.0", "end")

        for file in self.file_list:
            self.file_listbox.insert("end", f"✓ {file.name}\n")

        self.file_listbox.configure(state="disabled")

    def analyse_all(self):
        """Run analysis on all files in a background thread."""
        if not self.file_list:
            messagebox.showwarning("No files", "Please select at least one CSV file")
            return

        self.analyse_btn.configure(state="disabled", text="Analysing...")
        threading.Thread(target=self._run_analysis, daemon=True).start()

    def _run_analysis(self):
        """Background analysis worker."""
        try:
            window_str = self.window_var.get()
            window_s = {"10 min": 600, "15 min": 900, "20 min": 1200}[window_str]

            self.results.clear()
            results_lines = ["File | OCV (V) | R_DC (mΩ) | Surge (mV) | SOH_window (%) | SOH_cc (%)"]
            results_lines.append("-" * 80)

            for file_path in self.file_list:
                try:
                    # Load CSV
                    df = load(file_path)
                    self.current_df = df
                    self.current_file = file_path

                    # Run analysis
                    result = analyse(df, window_s=window_s)
                    self.results[str(file_path)] = result

                    # Save reports
                    save_reports(result, file_path)

                    # Format result line
                    ocv = f"{result.V_ocv_cell:.2f}" if result.V_ocv_cell else "N/A"
                    r_dc = f"{result.R_dc_cell_mOhm:.1f}" if result.R_dc_cell_mOhm else "N/A"
                    surge = f"{result.surge_mV:.1f}" if result.surge_mV else "N/A"
                    soh_w = f"{result.SOH_window_pct:.1f}" if result.SOH_window_pct else "N/A"
                    soh_cc = f"{result.SOH_cc_pct:.1f}" if result.SOH_cc_pct else "N/A"

                    results_lines.append(
                        f"{file_path.name[:20]:<20} | {ocv:>7} | {r_dc:>9} | {surge:>10} | {soh_w:>14} | {soh_cc:>11}"
                    )

                except Exception as e:
                    results_lines.append(f"{file_path.name:<20} | ERROR: {str(e)[:50]}")
                    print(f"Error analysing {file_path}: {traceback.format_exc()}")

            # Update results display
            self.after(0, self._update_results_display, results_lines)

        finally:
            self.after(0, lambda: self.analyse_btn.configure(state="normal", text="Analyse All"))

    def _update_results_display(self, results_lines):
        """Update results textbox with analysis results."""
        self.results_text.configure(state="normal")
        self.results_text.delete("1.0", "end")
        self.results_text.insert("1.0", "\n".join(results_lines))
        self.results_text.configure(state="disabled")

        # Plot first file's discharge curve
        if self.current_df is not None:
            self._plot_discharge_curve()

    def _plot_discharge_curve(self):
        """Plot discharge curve with window marker."""
        try:
            df = self.current_df
            seg_mask = df["Current"] < -500

            if not seg_mask.any():
                return

            # Get discharge segment
            from soh_engine import get_discharge_segment
            seg = get_discharge_segment(df)

            self.fig.clear()
            ax = self.fig.add_subplot(111)

            # Plot OCV-corrected voltage vs cumulative Ah
            if len(seg) > 5:
                ax.plot(seg["cum_mAh"], seg["Vcell_avg"], "b-", linewidth=2, label="V_cell avg")
                ax.axhline(y=2.5, color="r", linestyle="--", label="2.5V cutoff")
                ax.set_xlabel("Cumulative Ah (mAh)")
                ax.set_ylabel("Voltage (V/cell)")
                ax.set_title(f"Discharge Curve — {self.current_file.name}")
                ax.grid(True, alpha=0.3)
                ax.legend()

            self.canvas.draw()

        except Exception as e:
            print(f"Error plotting: {traceback.format_exc()}")

    # ─── OneDrive Sync Tab ────────────────────────────────────────────────

    def setup_sync_tab(self):
        """Set up the OneDrive sync tab."""
        tab = self.sync_tab

        ctk.CTkLabel(
            tab,
            text="OneDrive Integration",
            font=("Arial", 14, "bold"),
        ).pack(padx=10, pady=10, anchor="w")

        ctk.CTkLabel(
            tab,
            text="Status: Not signed in",
            text_color=("gray30", "gray70"),
        ).pack(padx=10, pady=5, anchor="w")

        ctk.CTkButton(
            tab,
            text="Sign in with Microsoft",
            command=lambda: messagebox.showinfo("Coming Soon", "OneDrive integration in next phase"),
            height=35,
        ).pack(padx=10, pady=10, fill="x")

        ctk.CTkLabel(
            tab,
            text="Feature coming soon: Upload CSV and reports to your OneDrive",
            text_color=("gray30", "gray70"),
            wraplength=400,
        ).pack(padx=10, pady=20)

    # ─── Settings Tab ─────────────────────────────────────────────────────

    def setup_settings_tab(self):
        """Set up the settings tab."""
        tab = self.settings_tab

        ctk.CTkLabel(
            tab,
            text="Settings",
            font=("Arial", 14, "bold"),
        ).pack(padx=10, pady=10, anchor="w")

        ctk.CTkLabel(
            tab,
            text=f"App: {APP_NAME} v{APP_VERSION}",
            text_color=("gray30", "gray70"),
        ).pack(padx=10, pady=5, anchor="w")

        ctk.CTkLabel(
            tab,
            text="Pack: Molicel P42A 6s3p (12,600 mAh nominal)",
            text_color=("gray30", "gray70"),
        ).pack(padx=10, pady=5, anchor="w")

        ctk.CTkLabel(
            tab,
            text="Algorithm: Coulomb counting + window-based IDW interpolation",
            text_color=("gray30", "gray70"),
            wraplength=400,
        ).pack(padx=10, pady=10, anchor="w")


def main():
    """Launch the application."""
    app = BatterySOHApp()
    app.mainloop()


if __name__ == "__main__":
    main()
