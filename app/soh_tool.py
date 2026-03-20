"""
Aereo Battery SOH Tool
Physics-based State of Health estimation from BQ40Z80 EVM logs.
Pack: 6S 3P Molicel P42A | Rated: 12,600 mAh | 25.2V max | 15.0V cutoff
Signals used: ElapsedTime, Voltage, Current, CellVolt1–6 (raw ADC only)
"""

import sys
import os
import json
import datetime
import numpy as np  # type: ignore[import-untyped]
import pandas as pd  # type: ignore[import-untyped]
from scipy.signal import savgol_filter  # type: ignore[import-untyped]
from scipy.interpolate import interp1d  # type: ignore[import-untyped]
from typing import Any

from PyQt6.QtWidgets import (  # type: ignore[import-untyped]
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QLabel, QPushButton, QListWidget, QListWidgetItem,
    QTabWidget, QFileDialog, QStatusBar, QFrame, QScrollArea,
    QMessageBox, QProgressBar, QToolBar, QDialog, QLineEdit,
    QFormLayout, QDialogButtonBox, QGroupBox, QGridLayout,
    QSizePolicy, QComboBox
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize  # type: ignore[import-untyped]
from PyQt6.QtGui import QFont, QColor, QPalette, QIcon, QAction  # type: ignore[import-untyped]

import pyqtgraph as pg  # type: ignore[import-untyped]

# ─── Constants ────────────────────────────────────────────────────────────────
PACK_RATED_MAH   = 12600.0
PACK_CELLS_S     = 6
PACK_CELLS_P     = 3
CELL_RATED_MAH   = 4200.0
CELL_MAX_V       = 4.20
CELL_NOM_V       = 3.60
CELL_CUTOFF_V    = 2.50
PACK_MAX_V       = CELL_MAX_V    * PACK_CELLS_S   # 25.2V
PACK_CUTOFF_V    = CELL_CUTOFF_V * PACK_CELLS_S   # 15.0V
DISCHARGE_THRESH = -0.5   # A — current below this = discharging
CHARGE_THRESH    =  0.5   # A — current above this = charging
MIN_DISCHARGE_S  = 30     # min seconds of discharge to be valid
RINT_WINDOW      = 5      # samples around current step for Rint

# Molicel P42A cell OCV vs SoC lookup (per-cell, linear-interpolated at runtime)
# Source: typical P42A datasheet discharge curve at 0.2C
_P42A_SOC_PTS = np.array([  0,   5,  10,  20,  30,  40,  50,  60,  70,  80,  90, 100], dtype=float)
_P42A_OCV_PTS = np.array([3.00, 3.20, 3.50, 3.60, 3.65, 3.70, 3.75, 3.80, 3.90, 4.02, 4.10, 4.20], dtype=float)

BASELINE_FILE    = os.path.join(os.path.dirname(__file__), "baseline.json")
DB_FILE          = os.path.join(os.path.dirname(__file__), "battery_db.json")
CAL_DB_FILE      = os.path.join(os.path.dirname(__file__), "calibration_db.json")

# ─── Colour palette ───────────────────────────────────────────────────────────
CLR_BG          = "#0d1117"
CLR_PANEL       = "#161b22"
CLR_BORDER      = "#30363d"
CLR_TEXT        = "#e6edf3"
CLR_TEXT_DIM    = "#7d8590"
CLR_ACCENT      = "#00b4d8"
CLR_ACCENT2     = "#f77f00"
CLR_GREEN       = "#3fb950"
CLR_YELLOW      = "#d29922"
CLR_RED         = "#f85149"
CLR_CELL_COLORS = ["#00b4d8","#3fb950","#f77f00","#e040fb","#ff6b6b","#ffd166"]

PG_BG           = "#161b22"
PG_FG           = "#e6edf3"
PG_GRID         = "#30363d"

# ─── Stylesheet ───────────────────────────────────────────────────────────────
STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {CLR_BG};
    color: {CLR_TEXT};
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12px;
}}
QToolBar {{
    background-color: {CLR_PANEL};
    border-bottom: 1px solid {CLR_BORDER};
    padding: 4px 8px;
    spacing: 8px;
}}
QPushButton {{
    background-color: {CLR_PANEL};
    color: {CLR_TEXT};
    border: 1px solid {CLR_BORDER};
    border-radius: 4px;
    padding: 6px 14px;
    font-family: 'Consolas', monospace;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: #21262d;
    border-color: {CLR_ACCENT};
}}
QPushButton:pressed {{
    background-color: #1c2128;
}}
QPushButton#primary {{
    background-color: {CLR_ACCENT};
    color: {CLR_BG};
    border: none;
    font-weight: bold;
}}
QPushButton#primary:hover {{
    background-color: #48cae4;
}}
QPushButton#danger {{
    border-color: {CLR_RED};
    color: {CLR_RED};
}}
QPushButton#baseline {{
    border-color: {CLR_GREEN};
    color: {CLR_GREEN};
}}
QPushButton#cal {{
    border-color: #e040fb;
    color: #e040fb;
}}
QPushButton#cal:hover {{
    background-color: #21262d;
    border-color: #e040fb;
}}
QListWidget {{
    background-color: {CLR_PANEL};
    border: 1px solid {CLR_BORDER};
    border-radius: 4px;
    color: {CLR_TEXT};
    padding: 2px;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 3px;
}}
QListWidget::item:selected {{
    background-color: #1f3a4a;
    color: {CLR_ACCENT};
}}
QListWidget::item:hover {{
    background-color: #21262d;
}}
QTabWidget::pane {{
    border: 1px solid {CLR_BORDER};
    background-color: {CLR_PANEL};
}}
QTabBar::tab {{
    background-color: {CLR_BG};
    color: {CLR_TEXT_DIM};
    border: 1px solid {CLR_BORDER};
    padding: 6px 16px;
    font-family: 'Consolas', monospace;
}}
QTabBar::tab:selected {{
    background-color: {CLR_PANEL};
    color: {CLR_ACCENT};
    border-bottom: 2px solid {CLR_ACCENT};
}}
QTabBar::tab:hover {{
    color: {CLR_TEXT};
}}
QStatusBar {{
    background-color: {CLR_PANEL};
    border-top: 1px solid {CLR_BORDER};
    color: {CLR_TEXT_DIM};
    font-size: 11px;
}}
QLabel#section {{
    color: {CLR_TEXT_DIM};
    font-size: 10px;
    letter-spacing: 1px;
    padding: 8px 4px 2px 4px;
}}
QLabel#metric_value {{
    color: {CLR_ACCENT};
    font-size: 22px;
    font-weight: bold;
}}
QLabel#metric_label {{
    color: {CLR_TEXT_DIM};
    font-size: 10px;
    letter-spacing: 1px;
}}
QFrame#card {{
    background-color: {CLR_PANEL};
    border: 1px solid {CLR_BORDER};
    border-radius: 6px;
}}
QFrame#divider {{
    background-color: {CLR_BORDER};
    max-height: 1px;
}}
QScrollBar:vertical {{
    background: {CLR_BG};
    width: 8px;
}}
QScrollBar::handle:vertical {{
    background: {CLR_BORDER};
    border-radius: 4px;
    min-height: 20px;
}}
QLineEdit {{
    background-color: {CLR_PANEL};
    border: 1px solid {CLR_BORDER};
    border-radius: 4px;
    color: {CLR_TEXT};
    padding: 5px 8px;
}}
QLineEdit:focus {{
    border-color: {CLR_ACCENT};
}}
QProgressBar {{
    background-color: {CLR_PANEL};
    border: 1px solid {CLR_BORDER};
    border-radius: 3px;
    text-align: center;
    color: {CLR_TEXT};
}}
QProgressBar::chunk {{
    background-color: {CLR_ACCENT};
    border-radius: 2px;
}}
"""

# ─── Analysis Engine ──────────────────────────────────────────────────────────

def parse_log(filepath: str) -> pd.DataFrame:
    """Parse BQ40Z80 EVM CSV log. Returns clean DataFrame with SI units.
    Handles BQ40Z80 EVM exports that have metadata rows before the data header.
    """
    # Scan for the line that contains the actual column headers (has 'ElapsedTime')
    header_row = 0
    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if "ElapsedTime" in line:
                header_row = i
                break

    df = pd.read_csv(filepath, skiprows=header_row)
    df.columns = df.columns.str.strip()

    required = ["ElapsedTime", "Voltage", "Current"]
    cell_cols = [f"CellVolt{i}" for i in range(1, 7)]
    for col in required:
        if col not in df.columns:
            raise ValueError(f"Required column '{col}' not found in log.")

    out = pd.DataFrame()
    out["time_s"]   = pd.to_numeric(df["ElapsedTime"], errors="coerce")
    out["voltage_V"] = pd.to_numeric(df["Voltage"], errors="coerce") / 1000.0
    out["current_A"] = pd.to_numeric(df["Current"], errors="coerce") / 1000.0

    for i, col in enumerate(cell_cols, 1):
        if col in df.columns:
            out[f"cell{i}_V"] = pd.to_numeric(df[col], errors="coerce") / 1000.0
        else:
            out[f"cell{i}_V"] = np.nan

    out = out.dropna(subset=["time_s", "voltage_V", "current_A"])
    out = out.sort_values("time_s").reset_index(drop=True)
    return out


def detect_segments(df: pd.DataFrame) -> dict:
    """Detect charge and discharge segments based on current sign."""
    I = df["current_A"].values
    discharge_mask = I < DISCHARGE_THRESH
    charge_mask    = I > CHARGE_THRESH

    # Find contiguous discharge segments
    discharge_segs = []
    in_seg = False
    seg_start = 0
    for i, val in enumerate(discharge_mask):
        if val and not in_seg:
            in_seg = True
            seg_start = i
        elif not val and in_seg:
            in_seg = False
            duration = df["time_s"].iloc[i-1] - df["time_s"].iloc[seg_start]
            if duration >= MIN_DISCHARGE_S:
                discharge_segs.append((seg_start, i-1))
    if in_seg:
        duration = df["time_s"].iloc[-1] - df["time_s"].iloc[seg_start]
        if duration >= MIN_DISCHARGE_S:
            discharge_segs.append((seg_start, len(df)-1))

    # Longest discharge segment is the main one
    main_discharge = None
    if discharge_segs:
        main_discharge = max(discharge_segs, key=lambda s: s[1]-s[0])

    charge_segs = []
    in_seg = False
    seg_start = 0
    for i, val in enumerate(charge_mask):
        if val and not in_seg:
            in_seg = True
            seg_start = i
        elif not val and in_seg:
            in_seg = False
            charge_segs.append((seg_start, i-1))
    if in_seg:
        charge_segs.append((seg_start, len(df)-1))

    main_charge = None
    if charge_segs:
        main_charge = max(charge_segs, key=lambda s: s[1]-s[0])

    return {
        "discharge_segments": discharge_segs,
        "charge_segments": charge_segs,
        "main_discharge": main_discharge,
        "main_charge": main_charge
    }


def coulomb_count(df: pd.DataFrame, seg: tuple) -> float:
    """Integrate |I|·dt over a segment. Returns capacity in mAh."""
    s, e = seg
    sub = df.iloc[s:e+1]
    t = sub["time_s"].values
    I = np.abs(sub["current_A"].values)
    dt = np.diff(t)
    I_avg = (I[:-1] + I[1:]) / 2.0
    Q_As = np.sum(I_avg * dt)   # Ampere-seconds
    return Q_As / 3.6            # → mAh


def estimate_rint(df: pd.DataFrame, seg: tuple) -> float:
    """
    Estimate internal resistance from voltage step at discharge onset.
    Uses ΔV / ΔI at the current step edge.
    Returns Rint in mΩ.
    """
    s, e = seg
    sub = df.iloc[max(0, s-RINT_WINDOW):min(len(df), e+1)]
    I = sub["current_A"].values
    V = sub["voltage_V"].values

    # Find where current crosses DISCHARGE_THRESH
    cross_idx = None
    for i in range(1, len(I)):
        if I[i] < DISCHARGE_THRESH and I[i-1] >= DISCHARGE_THRESH:
            cross_idx = i
            break

    if cross_idx is None or int(str(cross_idx)) < 2:
        return np.nan

    # Pre-step average (last few samples before step)
    idx_val = int(str(cross_idx))
    pre_V = float(np.mean(V[max(0, idx_val-3):idx_val]))
    pre_I = float(np.mean(I[max(0, idx_val-3):idx_val]))

    # Post-step average (first few samples after step)
    post_V = float(np.mean(V[idx_val:min(len(V), idx_val+3)]))
    post_I = float(np.mean(I[idx_val:min(len(I), idx_val+3)]))

    dV = pre_V - post_V
    dI = abs(post_I - pre_I)

    if dI < 0.1:
        return np.nan

    return (dV / dI) * 1000.0   # → mΩ


def compute_rint_profile(df: pd.DataFrame, seg: tuple, min_I: float = 0.3) -> tuple:
    """
    Compute Rint(t) = (V_OCV(SoC(t)) - V(t)) / |I(t)| throughout a discharge.
    Uses the Molicel P42A OCV vs SoC lookup table scaled to the 6S pack.
    Returns (Q_mah_array, voltage_array, Rint_mOhm_array).
    Only points where |I| > min_I A and Rint is in (0, 500) mΩ are returned.
    """
    s, e = seg
    sub = df.iloc[s:e+1]
    t = sub["time_s"].values
    I = sub["current_A"].values
    V = sub["voltage_V"].values

    # Cumulative discharged capacity (mAh)
    dt   = np.diff(t)
    Iavg = (np.abs(I[:-1]) + np.abs(I[1:])) / 2.0
    Q    = np.concatenate([[0], np.cumsum(Iavg * dt / 3.6)])
    Q_total = Q[-1]
    if Q_total < 10:
        return np.array([]), np.array([]), np.array([])

    # SoC and OCV (6S pack)
    SoC        = np.clip((1.0 - Q / Q_total) * 100.0, 0.0, 100.0)
    V_ocv_pack = np.interp(SoC, _P42A_SOC_PTS, _P42A_OCV_PTS) * 6.0

    I_abs = np.abs(I)
    mask  = I_abs > min_I
    Rint  = np.full(len(I), np.nan)
    Rint[mask] = np.clip(
        (V_ocv_pack[mask] - V[mask]) / I_abs[mask] * 1000.0, 0.0, 500.0)

    valid = mask & np.isfinite(Rint) & (Rint > 0) & (Rint < 500)
    if not np.any(valid):
        return np.array([]), np.array([]), np.array([])
    return Q[valid], V[valid], Rint[valid]


def compute_surge_profile(df: pd.DataFrame, seg: tuple, min_I: float = 0.3) -> tuple:
    """
    Compute instantaneous voltage sag = V_OCV(SoC) - V_measured throughout discharge.
    This is the voltage depression caused by internal resistance under load.
    Returns (Q_mah_array, voltage_array, surge_mV_array).
    """
    s, e = seg
    sub = df.iloc[s:e+1]
    t = sub["time_s"].values
    I = sub["current_A"].values
    V = sub["voltage_V"].values

    dt   = np.diff(t)
    Iavg = (np.abs(I[:-1]) + np.abs(I[1:])) / 2.0
    Q    = np.concatenate([[0], np.cumsum(Iavg * dt / 3.6)])
    Q_total = Q[-1]
    if Q_total < 10:
        return np.array([]), np.array([]), np.array([])

    SoC        = np.clip((1.0 - Q / Q_total) * 100.0, 0.0, 100.0)
    V_ocv_pack = np.interp(SoC, _P42A_SOC_PTS, _P42A_OCV_PTS) * 6.0
    surge_mV   = (V_ocv_pack - V) * 1000.0   # positive = voltage is below OCV

    I_abs = np.abs(I)
    mask  = (I_abs > min_I) & (surge_mV > 0) & (surge_mV < 5000)
    if not np.any(mask):
        return np.array([]), np.array([]), np.array([])
    return Q[mask], V[mask], surge_mV[mask]


def compute_ica(df: pd.DataFrame, seg: tuple) -> tuple:
    """
    Compute Incremental Capacity Analysis (dQ/dV) over a segment.
    Returns (voltage_array, dQdV_array).
    """
    s, e = seg
    sub = df.iloc[s:e+1].copy()

    t = sub["time_s"].values
    I = sub["current_A"].values
    V = sub["voltage_V"].values

    # Build cumulative Q
    dt = np.diff(t)
    I_avg = (np.abs(I[:-1]) + np.abs(I[1:])) / 2.0
    dQ = I_avg * dt / 3.6   # mAh increments
    Q = np.concatenate([[0], np.cumsum(dQ)])

    # Sort by voltage (discharge goes V high → low)
    sort_idx = np.argsort(V)
    V_sorted = V[sort_idx]
    Q_sorted = Q[sort_idx]

    V_unique, idx_unique = np.unique(V_sorted, return_index=True)
    if not isinstance(V_unique, np.ndarray):
        return np.array([]), np.array([])
    Q_unique = Q_sorted[idx_unique]

    if getattr(V_unique, "size", 0) < 20:
        return np.array([]), np.array([])

    _V_min = float(np.min(V_unique))
    _V_max = float(np.max(V_unique))
    
    # Interpolate onto uniform voltage grid
    V_grid = np.linspace(_V_min, _V_max, 500)
    try:
        f = interp1d(V_unique, Q_unique, kind='linear', fill_value='extrapolate')
        Q_grid = f(V_grid)
    except Exception:
        return np.array([]), np.array([])

    # dQ/dV
    dQdV = np.gradient(Q_grid, V_grid)

    # Smooth with Savitzky-Golay
    window = min(51, len(dQdV) - (len(dQdV) % 2 == 0))
    if window < 5:
        window = 5
    if window % 2 == 0:
        window += 1
    try:
        dQdV_smooth = savgol_filter(dQdV, window_length=window, polyorder=3)
    except Exception:
        dQdV_smooth = dQdV

    return V_grid, dQdV_smooth


def compute_soh(Q_mah: float, Rint_mOhm: float,
                baseline: dict, mode: str = "Full") -> dict[str, Any]:
    """
    Fuse capacity and Rint into SOH%.
    Returns dict with all intermediate values.
    """
    results: dict[str, Any] = {}

    # Capacity SOH
    if Q_mah > 0:
        soh_cap = float(Q_mah / PACK_RATED_MAH) * 100.0
        results["soh_cap_pct"]       = round(soh_cap, 1)  # type: ignore[call-overload]
        results["capacity_mah"]      = round(float(Q_mah), 0)  # type: ignore[call-overload]
        results["capacity_fade_mah"] = round(float(PACK_RATED_MAH - Q_mah), 0)  # type: ignore[call-overload]
        results["capacity_fade_pct"] = round(float((1 - Q_mah / PACK_RATED_MAH) * 100.0), 1)  # type: ignore[call-overload]
    else:
        results["soh_cap_pct"]       = None
        results["capacity_mah"]      = None
        results["capacity_fade_mah"] = None
        results["capacity_fade_pct"] = None

    # Rint SOH (relative to baseline)
    r_val = float(Rint_mOhm)
    results["rint_mOhm"] = round(r_val, 2) if not np.isnan(r_val) else None  # type: ignore[call-overload]
    b_rint = baseline.get("rint_mOhm") if baseline else None
    if results["rint_mOhm"] and b_rint:
        rint_ratio = float(b_rint) / float(results["rint_mOhm"])
        soh_rint   = min(100.0, float(rint_ratio) * 100.0)
        results["soh_rint_pct"]         = round(float(soh_rint), 1)  # type: ignore[call-overload]
        results["rint_degradation_pct"] = round(float((1.0 - float(rint_ratio)) * 100.0), 1)  # type: ignore[call-overload]
        results["rint_baseline_mOhm"]   = round(float(b_rint), 2)  # type: ignore[call-overload]
    else:
        results["soh_rint_pct"]         = None
        results["rint_degradation_pct"] = None
        results["rint_baseline_mOhm"]   = b_rint

    # Fused SOH
    valid = []
    if mode == "Full":
        if results["soh_cap_pct"] is not None:
            valid.append((results["soh_cap_pct"], 0.65))
        if results["soh_rint_pct"] is not None:
            valid.append((results["soh_rint_pct"], 0.35))
    elif mode == "Short":
        if results["soh_rint_pct"] is not None:
            valid.append((results["soh_rint_pct"], 1.0))
        results["soh_cap_pct"] = None
        results["capacity_mah"] = None
        results["capacity_fade_mah"] = None
        results["capacity_fade_pct"] = None

    if valid:
        total_w = sum(w for _, w in valid)
        fused   = sum(v * w for v, w in valid) / total_w
        results["soh_final_pct"] = round(fused, 1)  # type: ignore[call-overload]
    else:
        results["soh_final_pct"] = None

    # SOH label
    soh = results["soh_final_pct"]
    if soh is None:
        results["condition"] = "UNKNOWN"
        results["condition_color"] = CLR_TEXT_DIM
    elif float(soh) >= 85:
        results["condition"] = "GOOD"
        results["condition_color"] = CLR_GREEN
    elif float(soh) >= 70:
        results["condition"] = "FAIR"
        results["condition_color"] = CLR_YELLOW
    elif float(soh) >= 50:
        results["condition"] = "DEGRADED"
        results["condition_color"] = CLR_ACCENT2
    else:
        results["condition"] = "REPLACE"
        results["condition_color"] = CLR_RED

    return results


def apply_cal_db_to_soh(results: dict[str, Any], Rint_mOhm: float, cal_db: dict, mode: str = "Full") -> dict[str, Any]:
    """
    When calibration DB has ≥2 entries with valid Rint, replace the single-baseline
    Rint SOH with an interpolated value from the calibration curve, then recompute
    the fused SOH and condition label.
    """
    if not cal_db or len(cal_db) < 2:
        return results
    if Rint_mOhm is None or np.isnan(Rint_mOhm):
        return results

    entries = [e for e in cal_db.values()
               if e.get("measured_rint_mohm") and e.get("soh_percent")]
    if len(entries) < 2:
        return results

    entries.sort(key=lambda e: e["measured_rint_mohm"])
    rint_vals = np.array([e["measured_rint_mohm"] for e in entries])
    soh_vals  = np.array([e["soh_percent"]        for e in entries])
    cap_vals  = np.array([e["measured_capacity_mah"] for e in entries])

    soh_from_rint = float(np.interp(Rint_mOhm, rint_vals, soh_vals))
    soh_from_rint = max(0.0, min(100.0, soh_from_rint))

    results["soh_rint_pct"]    = round(float(soh_from_rint), 1)  # type: ignore[call-overload]
    results["rint_cal_source"] = "calibration_db"
    results["rint_cal_points"] = len(entries)

    # In Short Pulse mode, estimate full capacity from the curve mapping Rint -> Capacity
    if mode == "Short":
        cap_from_rint = float(np.interp(Rint_mOhm, rint_vals, cap_vals))
        cap_from_rint = max(0.0, float(cap_from_rint))
        results["capacity_mah"] = round(cap_from_rint)  # type: ignore[call-overload]
        results["capacity_fade_mah"] = round(float(PACK_RATED_MAH) - float(cap_from_rint))  # type: ignore[call-overload]
        pct_val = (1.0 - float(cap_from_rint) / float(PACK_RATED_MAH)) * 100.0
        results["capacity_fade_pct"] = round(float(pct_val), 1)  # type: ignore[call-overload]
        results["soh_cap_pct"] = round(float(soh_from_rint), 1)  # type: ignore[call-overload]

    # Recompute fused SOH with updated Rint component
    valid = []
    if mode == "Full":
        if results.get("soh_cap_pct") is not None:
            valid.append((results["soh_cap_pct"], 0.65))
        if results["soh_rint_pct"] is not None:
            valid.append((results["soh_rint_pct"], 0.35))
    elif mode == "Short":
        if results["soh_rint_pct"] is not None:
            valid.append((results["soh_rint_pct"], 1.0))

    if valid:
        total_w = sum(w for _, w in valid)
        fused   = sum(v * w for v, w in valid) / float(total_w)
        results["soh_final_pct"] = round(float(fused), 1)  # type: ignore[call-overload]

    # Re-apply condition label
    soh = results["soh_final_pct"]
    if soh is None:
        results["condition"]       = "UNKNOWN"
        results["condition_color"] = str(CLR_TEXT_DIM)
    elif float(soh) >= 85:
        results["condition"]       = "GOOD"
        results["condition_color"] = str(CLR_GREEN)
    elif float(soh) >= 70:
        results["condition"]       = "FAIR"
        results["condition_color"] = str(CLR_YELLOW)
    elif float(soh) >= 50:
        results["condition"]       = "DEGRADED"
        results["condition_color"] = str(CLR_ACCENT2)
    else:
        results["condition"]       = "REPLACE"
        results["condition_color"] = str(CLR_RED)

    return results


def cell_balance_stats(df: pd.DataFrame) -> dict:
    """Compute per-cell statistics across the log."""
    stats = {}
    for i in range(1, 7):
        col = f"cell{i}_V"
        if col in df.columns and not df[col].isna().all():
            stats[f"cell{i}"] = {
                "min":  round(df[col].min(), 4),
                "max":  round(df[col].max(), 4),
                "mean": round(df[col].mean(), 4),
            }
    # Imbalance: max spread at any sample
    cell_cols = [f"cell{i}_V" for i in range(1, 7) if f"cell{i}_V" in df.columns]
    if len(cell_cols) > 1:
        cell_matrix = df[cell_cols].dropna(how='any')
        if not cell_matrix.empty:
            spread = cell_matrix.max(axis=1) - cell_matrix.min(axis=1)
            stats["max_imbalance_mV"] = round(spread.max() * 1000, 1)
            stats["avg_imbalance_mV"] = round(spread.mean() * 1000, 1)
    return stats


# ─── Analysis Worker Thread ───────────────────────────────────────────────────

class AnalysisWorker(QThread):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(dict)
    error    = pyqtSignal(str)

    def __init__(self, filepath: str, baseline: dict, cal_db: dict, mode: str = "Full"):
        super().__init__()
        self.filepath = filepath
        self.baseline = baseline
        self.cal_db   = cal_db
        self.mode     = mode

    def run(self):
        try:
            self.progress.emit(10, "Parsing log...")
            df = parse_log(self.filepath)

            self.progress.emit(30, "Detecting segments...")
            segs = detect_segments(df)

            main_dis = segs["main_discharge"]
            main_chg = segs["main_charge"]

            self.progress.emit(50, "Coulomb counting discharge...")
            Q_mah = coulomb_count(df, main_dis) if main_dis else 0.0

            self.progress.emit(60, "Estimating Rint...")
            Rint = estimate_rint(df, main_dis) if main_dis else np.nan

            self.progress.emit(65, "Computing Rint profile...")
            rint_Q, rint_V_arr, rint_profile = (np.array([]), np.array([]), np.array([]))
            if main_dis:
                rint_Q, rint_V_arr, rint_profile = compute_rint_profile(df, main_dis)

            self.progress.emit(68, "Computing surge profile...")
            surge_Q, surge_V_arr, surge_mV = (np.array([]), np.array([]), np.array([]))
            if main_dis:
                surge_Q, surge_V_arr, surge_mV = compute_surge_profile(df, main_dis)

            self.progress.emit(70, "Computing ICA...")
            seg_for_ica = main_dis if main_dis else main_chg
            ica_V, ica_dQdV = (np.array([]), np.array([]))
            if seg_for_ica:
                ica_V, ica_dQdV = compute_ica(df, seg_for_ica)

            self.progress.emit(85, "Computing SOH...")
            soh = compute_soh(Q_mah, Rint, self.baseline, self.mode)
            soh = apply_cal_db_to_soh(soh, Rint, self.cal_db, self.mode)

            self.progress.emit(90, "Cell balance stats...")
            cell_stats = cell_balance_stats(df)

            self.progress.emit(100, "Done.")
            self.finished.emit({
                "df":           df,
                "segments":     segs,
                "Q_mah":        Q_mah,
                "Rint_mOhm":    Rint,
                "rint_Q":       rint_Q,
                "rint_V_arr":   rint_V_arr,
                "rint_profile": rint_profile,
                "surge_Q":      surge_Q,
                "surge_V_arr":  surge_V_arr,
                "surge_mV":     surge_mV,
                "ica_V":        ica_V,
                "ica_dQdV":     ica_dQdV,
                "soh":          soh,
                "cell_stats":   cell_stats,
                "filepath":     self.filepath,
                "timestamp":    datetime.datetime.now().isoformat(timespec='seconds')
            })
        except Exception as ex:
            self.error.emit(str(ex))


class BatchCalWorker(QThread):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(list, list)

    def __init__(self, filepaths):
        super().__init__()
        self.filepaths = filepaths

    def run(self):
        successes = []
        errors = []
        total = len(self.filepaths)
        for i, path in enumerate(self.filepaths):
            try:
                self.progress.emit(int((i / total) * 100), f"Processing {i+1}/{total}...")
                df = parse_log(path)
                segs = detect_segments(df)
                main_dis = segs["main_discharge"]
                if not main_dis:
                    errors.append(f"{os.path.basename(path)}: No valid discharge segment.")
                    continue
                
                Q_mah = coulomb_count(df, main_dis)
                Rint = estimate_rint(df, main_dis)
                cell_stats = cell_balance_stats(df)
                
                res = {
                    "filepath": path,
                    "Q_mah": Q_mah,
                    "Rint_mOhm": Rint,
                    "cell_stats": cell_stats,
                    "timestamp": datetime.datetime.now().isoformat(timespec='seconds')
                }
                successes.append(res)
            except Exception as e:
                errors.append(f"{os.path.basename(path)}: {str(e)}")
                
        self.progress.emit(100, "Batch complete.")
        self.finished.emit(successes, errors)


# ─── Report Generator ─────────────────────────────────────────────────────────

def generate_pdf_report(result: dict, battery_id: str, save_path: str):
    from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle  # type: ignore[import-untyped]
    from reportlab.lib.units import mm  # type: ignore[import-untyped]
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable  # type: ignore[import-untyped]
    from reportlab.lib.colors import HexColor  # type: ignore[import-untyped]

    BG   = HexColor("#0d1117")
    ACC  = HexColor("#00b4d8")
    TXT  = HexColor("#e6edf3")
    DIM  = HexColor("#7d8590")
    GRN  = HexColor("#3fb950")
    YLW  = HexColor("#d29922")
    RED  = HexColor("#f85149")

    doc = SimpleDocTemplate(save_path, pagesize=A4,
                            leftMargin=20*mm, rightMargin=20*mm,
                            topMargin=20*mm, bottomMargin=20*mm)

    soh    = result["soh"]
    cell_s = result["cell_stats"]
    ts     = result["timestamp"]

    COND_CLR = {"GOOD": GRN, "FAIR": YLW, "DEGRADED": YLW, "REPLACE": RED}.get(
        soh.get("condition", ""), DIM)

    styles = getSampleStyleSheet()
    title_style  = ParagraphStyle("title",  fontName="Helvetica-Bold", fontSize=20, textColor=ACC, spaceAfter=2*mm)
    head_style   = ParagraphStyle("head",   fontName="Helvetica-Bold", fontSize=13, textColor=TXT, spaceAfter=1*mm, spaceBefore=4*mm)
    body_style   = ParagraphStyle("body",   fontName="Helvetica",      fontSize=10, textColor=DIM, spaceAfter=1*mm)

    def tbl(data, col_widths=None):
        t = Table(data, colWidths=col_widths)
        t.setStyle(TableStyle([
            ("BACKGROUND",  (0, 0), (-1, 0),  HexColor("#161b22")),
            ("TEXTCOLOR",   (0, 0), (-1, 0),  ACC),
            ("FONTNAME",    (0, 0), (-1, 0),  "Helvetica-Bold"),
            ("FONTSIZE",    (0, 0), (-1, -1), 9),
            ("TEXTCOLOR",   (0, 1), (-1, -1), TXT),
            ("FONTNAME",    (0, 1), (-1, -1), "Courier"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [HexColor("#161b22"), HexColor("#0d1117")]),
            ("GRID",        (0, 0), (-1, -1), 0.5, HexColor("#30363d")),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING",    (0, 0), (-1, -1), 4),
            ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ]))
        return t

    story = []

    # Header
    story.append(Paragraph("AEREO // BATTERY SOH REPORT", title_style))
    story.append(HRFlowable(width="100%", thickness=1, color=ACC, spaceAfter=4*mm))
    story.append(Paragraph(f"Battery ID: <b>{battery_id}</b>  |  Pack: 6S 3P Molicel P42A  |  Rated: 12,600 mAh", body_style))
    story.append(Paragraph(f"Log file: {os.path.basename(result['filepath'])}", body_style))
    story.append(Paragraph(f"Analysis timestamp: {ts}", body_style))
    story.append(Spacer(1, 4*mm))

    # SOH summary
    story.append(Paragraph("STATE OF HEALTH SUMMARY", head_style))
    soh_data = [["Parameter", "Value", "Notes"]]
    soh_f = soh.get("soh_final_pct")
    soh_data.append(["SOH (Fused)",
                     f"{soh_f:.1f} %" if soh_f else "N/A",
                     soh.get("condition", "—")])
    soh_data.append(["SOH (Capacity)",
                     f"{soh.get('soh_cap_pct'):.1f} %" if soh.get("soh_cap_pct") else "N/A",
                     "Weight: 65%"])
    soh_data.append(["SOH (Rint)",
                     f"{soh.get('soh_rint_pct'):.1f} %" if soh.get("soh_rint_pct") else "N/A",
                     "Weight: 35%"])
    story.append(tbl(soh_data, [70*mm, 40*mm, None]))
    story.append(Spacer(1, 3*mm))

    # Capacity
    story.append(Paragraph("CAPACITY ANALYSIS", head_style))
    cap_data = [["Parameter", "Value"]]
    cap_data.append(["Measured discharge capacity",
                     f"{soh.get('capacity_mah') or 0:,.0f} mAh"])
    cap_data.append(["Rated capacity (6S 3P P42A)",
                     f"{PACK_RATED_MAH:,.0f} mAh"])
    cap_data.append(["Capacity fade",
                     f"{soh.get('capacity_fade_mah') or 0:,.0f} mAh  ({soh.get('capacity_fade_pct') or 0:.1f} %)"])
    story.append(tbl(cap_data, [100*mm, None]))
    story.append(Spacer(1, 3*mm))

    # Rint
    story.append(Paragraph("INTERNAL RESISTANCE", head_style))
    rint_data = [["Parameter", "Value"]]
    rint_data.append(["Measured Rint (pack)",
                     f"{soh.get('rint_mOhm', 'N/A')} mΩ" if soh.get("rint_mOhm") else "N/A"])
    rint_data.append(["Baseline Rint",
                     f"{soh.get('rint_baseline_mOhm', 'N/A')} mΩ" if soh.get("rint_baseline_mOhm") else "No baseline set"])
    rint_data.append(["Rint degradation",
                     f"{soh.get('rint_degradation_pct', 'N/A')} %" if soh.get("rint_degradation_pct") is not None else "N/A"])
    story.append(tbl(rint_data, [100*mm, None]))
    story.append(Spacer(1, 3*mm))

    # Cell balance
    story.append(Paragraph("CELL BALANCE", head_style))
    cb_data = [["Cell", "Min (V)", "Mean (V)", "Max (V)"]]
    for i in range(1, 7):
        cs = cell_s.get(f"cell{i}")
        if cs:
            cb_data.append([f"Cell {i}",
                            f"{cs['min']:.4f}",
                            f"{cs['mean']:.4f}",
                            f"{cs['max']:.4f}"])
    cb_data.append(["Max imbalance", f"{cell_s.get('max_imbalance_mV', 'N/A')} mV", "", ""])
    cb_data.append(["Avg imbalance", f"{cell_s.get('avg_imbalance_mV', 'N/A')} mV", "", ""])
    story.append(tbl(cb_data, [30*mm, 45*mm, 45*mm, None]))
    story.append(Spacer(1, 3*mm))

    # Footer
    story.append(HRFlowable(width="100%", thickness=0.5, color=HexColor("#30363d"), spaceAfter=2*mm))
    story.append(Paragraph(
        f"Generated by Aereo SOH Tool  |  Physics-based analysis  |  No ML  |  {ts}",
        body_style))

    doc.build(story)


def generate_html_report(result: dict, battery_id: str, save_path: str):
    soh    = result["soh"]
    cell_s = result["cell_stats"]
    ts     = result["timestamp"]

    def row(k, v, note=""):
        return f"<tr><td>{k}</td><td class='val'>{v}</td><td class='note'>{note}</td></tr>"

    def cell_row(i, cs):
        return (f"<tr><td>Cell {i}</td>"
                f"<td class='val'>{cs['min']:.4f} V</td>"
                f"<td class='val'>{cs['mean']:.4f} V</td>"
                f"<td class='val'>{cs['max']:.4f} V</td></tr>")

    soh_f   = soh.get("soh_final_pct")
    cond    = soh.get("condition", "UNKNOWN")
    cond_c  = {"GOOD":"#3fb950","FAIR":"#d29922","DEGRADED":"#f77f00","REPLACE":"#f85149"}.get(cond, "#7d8590")

    cell_rows = ""
    for i in range(1, 7):
        cs = cell_s.get(f"cell{i}")
        if cs:
            cell_rows += cell_row(i, cs)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>SOH Report – {battery_id}</title>
<style>
  body {{ background:#0d1117; color:#e6edf3; font-family:'Courier New',monospace; margin:0; padding:32px; }}
  h1 {{ color:#00b4d8; letter-spacing:2px; margin-bottom:4px; }}
  h2 {{ color:#7d8590; font-size:11px; letter-spacing:2px; margin-top:28px; margin-bottom:8px; border-bottom:1px solid #30363d; padding-bottom:4px; }}
  .badge {{ display:inline-block; background:{cond_c}22; color:{cond_c}; border:1px solid {cond_c}; border-radius:4px; padding:2px 12px; font-size:13px; font-weight:bold; letter-spacing:1px; }}
  .soh-number {{ font-size:52px; font-weight:bold; color:#00b4d8; line-height:1; }}
  .soh-unit {{ font-size:18px; color:#7d8590; }}
  .meta {{ color:#7d8590; font-size:11px; margin-bottom:20px; }}
  table {{ width:100%; border-collapse:collapse; margin-bottom:12px; }}
  th {{ background:#161b22; color:#00b4d8; text-align:left; padding:6px 10px; font-size:10px; letter-spacing:1px; border:1px solid #30363d; }}
  td {{ padding:6px 10px; border:1px solid #30363d; font-size:12px; }}
  tr:nth-child(even) td {{ background:#161b22; }}
  td.val {{ color:#e6edf3; }}
  td.note {{ color:#7d8590; font-size:10px; }}
  .grid {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:16px; margin-bottom:20px; }}
  .card {{ background:#161b22; border:1px solid #30363d; border-radius:6px; padding:16px; }}
  .card .cv {{ font-size:24px; font-weight:bold; color:#00b4d8; }}
  .card .cl {{ font-size:10px; color:#7d8590; letter-spacing:1px; margin-top:4px; }}
  hr {{ border:none; border-top:1px solid #30363d; margin:20px 0; }}
  footer {{ color:#7d8590; font-size:10px; margin-top:32px; }}
</style>
</head>
<body>
<h1>⚡ AEREO // BATTERY SOH REPORT</h1>
<div class="meta">Battery ID: <b>{battery_id}</b> &nbsp;|&nbsp; Pack: 6S 3P Molicel P42A &nbsp;|&nbsp; Rated: 12,600 mAh &nbsp;|&nbsp; {ts}</div>

<div style="display:flex;align-items:center;gap:24px;margin-bottom:24px;">
  <div>
    <div class="soh-number">{f"{soh_f:.1f}" if soh_f else "—"}<span class="soh-unit"> %</span></div>
    <div style="color:#7d8590;font-size:11px;letter-spacing:1px;margin-top:4px;">STATE OF HEALTH</div>
  </div>
  <div class="badge">{cond}</div>
</div>

<div class="grid">
  <div class="card">
    <div class="cv">{f"{soh.get('soh_cap_pct'):.1f} %" if soh.get("soh_cap_pct") else "N/A"}</div>
    <div class="cl">CAPACITY SOH (65%)</div>
  </div>
  <div class="card">
    <div class="cv">{f"{soh.get('soh_rint_pct'):.1f} %" if soh.get("soh_rint_pct") else "N/A"}</div>
    <div class="cl">RINT SOH (35%)</div>
  </div>
  <div class="card">
    <div class="cv">{f"{soh.get('rint_mOhm'):.1f} mΩ" if soh.get("rint_mOhm") else "N/A"}</div>
    <div class="cl">INTERNAL RESISTANCE</div>
  </div>
</div>

<h2>CAPACITY</h2>
<table>
  <tr><th>Parameter</th><th>Value</th><th>Notes</th></tr>
  {row("Measured discharge capacity", f"{soh.get('capacity_mah') or 0:,.0f} mAh")}
  {row("Rated capacity", f"{PACK_RATED_MAH:,.0f} mAh", "6S 3P P42A")}
  {row("Capacity fade", f"{soh.get('capacity_fade_mah') or 0:,.0f} mAh ({soh.get('capacity_fade_pct') or 0:.1f} %)")}
</table>

<h2>INTERNAL RESISTANCE</h2>
<table>
  <tr><th>Parameter</th><th>Value</th><th>Notes</th></tr>
  {row("Measured Rint (pack)", f"{soh.get('rint_mOhm','N/A')} mΩ" if soh.get('rint_mOhm') else "N/A")}
  {row("Baseline Rint", f"{soh.get('rint_baseline_mOhm','N/A')} mΩ" if soh.get('rint_baseline_mOhm') else "No baseline set")}
  {row("Rint degradation", f"{soh.get('rint_degradation_pct','N/A')} %" if soh.get('rint_degradation_pct') is not None else "N/A")}
</table>

<h2>CELL BALANCE</h2>
<table>
  <tr><th>Cell</th><th>Min</th><th>Mean</th><th>Max</th></tr>
  {cell_rows}
  <tr><td>Max imbalance</td><td class="val">{cell_s.get('max_imbalance_mV','N/A')} mV</td><td></td><td></td></tr>
  <tr><td>Avg imbalance</td><td class="val">{cell_s.get('avg_imbalance_mV','N/A')} mV</td><td></td><td></td></tr>
</table>

<hr>
<footer>Generated by Aereo SOH Tool &nbsp;|&nbsp; Physics-based analysis &nbsp;|&nbsp; No ML &nbsp;|&nbsp; {ts}<br>
Log: {os.path.basename(result['filepath'])}</footer>
</body>
</html>"""

    with open(save_path, "w", encoding="utf-8") as f:
        f.write(html)


# ─── Metric Card Widget ───────────────────────────────────────────────────────

class MetricCard(QFrame):
    def __init__(self, label: str, parent=None):
        super(QFrame, self).__init__(parent)
        self.setObjectName("card")
        self.setFixedHeight(72)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        self.val_lbl = QLabel("—")
        self.val_lbl.setObjectName("metric_value")
        self.lbl = QLabel(label.upper())
        self.lbl.setObjectName("metric_label")
        lay.addWidget(self.val_lbl)
        lay.addWidget(self.lbl)

    def set_value(self, text: str, color: str = CLR_ACCENT):
        self.val_lbl.setText(text)
        self.val_lbl.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: bold;")

    def reset(self):
        self.val_lbl.setText("—")
        self.val_lbl.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 22px; font-weight: bold;")


# ─── Calibration DB Dialog ────────────────────────────────────────────────────

class CalDbDialog(QDialog):
    """Dialog to collect cycle count and notes when adding a battery to the calibration DB."""
    def __init__(self, battery_id: str, capacity_mah: float, rint_mohm: float, parent=None):
        super(QDialog, self).__init__(parent)
        self.setWindowTitle("Add to Calibration Database")
        self.setFixedWidth(380)

        soh_pct = round(float(capacity_mah / PACK_RATED_MAH * 100.0), 1) if capacity_mah else 0.0  # type: ignore[call-overload]
        self.soh_pct = soh_pct

        lay = QFormLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(16, 16, 16, 16)

        self.id_edit = QLineEdit(battery_id)
        lay.addRow("Battery ID:", self.id_edit)

        soh_lbl = QLabel(f"<b>{soh_pct:.1f} %</b>  ({capacity_mah:,.0f} mAh ÷ 12 600 mAh × 100)" if capacity_mah else "N/A")
        soh_lbl.setStyleSheet(f"color: {CLR_ACCENT};")
        lay.addRow("SOH (auto):", soh_lbl)

        rint_lbl = QLabel(f"{rint_mohm:.1f} mΩ" if rint_mohm else "N/A")
        rint_lbl.setStyleSheet(f"color: {CLR_ACCENT2};")
        lay.addRow("Rint (mΩ):", rint_lbl)

        self.cycle_edit = QLineEdit()
        self.cycle_edit.setPlaceholderText("e.g. 0, 50, 120, 300 …")
        lay.addRow("Cycle count:", self.cycle_edit)

        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("e.g. new battery, storage aged, field return …")
        lay.addRow("Notes:", self.notes_edit)

        hint = QLabel("SOH is calculated from discharge capacity — no manual entry needed.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 10px;")
        lay.addRow(hint)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addRow(btns)


# ─── Main Window ──────────────────────────────────────────────────────────────

class SOHMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Aereo Battery SOH Tool  |  6S 3P P42A  |  12,600 mAh")
        self.resize(1400, 860)
        self.setMinimumSize(1100, 700)

        self.baseline       = self._load_baseline()
        self.battery_db     = self._load_db()
        self.cal_db         = self._load_cal_db()
        self.current_result = None
        self.worker         = None

        pg.setConfigOption("background", PG_BG)
        pg.setConfigOption("foreground", PG_FG)

        self._build_ui()
        self._refresh_db_list()
        self._refresh_cal_list()
        self.statusBar().showMessage("Ready  |  Load a CSV log to begin.")

    # ── Persistence ──────────────────────────────────────────────────────────

    def _load_baseline(self) -> dict:
        if os.path.exists(BASELINE_FILE):
            try:
                with open(BASELINE_FILE) as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_baseline(self, data: dict):
        with open(BASELINE_FILE, "w") as f:
            json.dump(data, f, indent=2)
        self.baseline = data

    def _load_db(self) -> dict:
        if os.path.exists(DB_FILE):
            try:
                with open(DB_FILE) as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_db(self):
        with open(DB_FILE, "w") as f:
            json.dump(self.battery_db, f, indent=2)

    def _load_cal_db(self) -> dict:
        if os.path.exists(CAL_DB_FILE):
            try:
                with open(CAL_DB_FILE) as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _save_cal_db(self):
        with open(CAL_DB_FILE, "w") as f:
            json.dump(self.cal_db, f, indent=2)

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        self._build_toolbar()
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(1)
        splitter.setStyleSheet(f"QSplitter::handle {{ background: {CLR_BORDER}; }}")

        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_center_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setSizes([220, 900, 280])
        splitter.setStretchFactor(1, 1)

        root.addWidget(splitter)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setFixedHeight(14)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        sb.addPermanentWidget(self.progress_bar)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)

        self.btn_load = QPushButton("⊕  Load CSV")
        self.btn_load.setObjectName("primary")
        self.btn_load.setFixedWidth(120)
        self.btn_load.clicked.connect(self.load_csv)
        tb.addWidget(self.btn_load)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Full Discharge", "Short Pulse"])
        self.mode_combo.setToolTip("Analysis Mode")
        tb.addWidget(self.mode_combo)

        tb.addSeparator()

        self.btn_baseline = QPushButton("★  Set as Baseline")
        self.btn_baseline.setObjectName("baseline")
        self.btn_baseline.setEnabled(False)
        self.btn_baseline.clicked.connect(self.set_baseline)
        tb.addWidget(self.btn_baseline)

        self.btn_cal_db = QPushButton("◈  Add to Cal DB")
        self.btn_cal_db.setObjectName("cal")
        self.btn_cal_db.setEnabled(False)
        self.btn_cal_db.clicked.connect(self.save_to_cal_db)
        tb.addWidget(self.btn_cal_db)

        tb.addSeparator()

        self.btn_report_pdf = QPushButton("⬇  PDF Report")
        self.btn_report_pdf.setEnabled(False)
        self.btn_report_pdf.clicked.connect(self.export_pdf)
        tb.addWidget(self.btn_report_pdf)

        self.btn_report_html = QPushButton("⬇  HTML Report")
        self.btn_report_html.setEnabled(False)
        self.btn_report_html.clicked.connect(self.export_html)
        tb.addWidget(self.btn_report_html)

        tb.addSeparator()

        self.baseline_lbl = QLabel()
        self._update_baseline_label()
        self.baseline_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; padding: 0 8px; font-size: 11px;")
        tb.addWidget(self.baseline_lbl)

        self.cal_lbl = QLabel()
        self.cal_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; padding: 0 8px; font-size: 11px;")
        tb.addWidget(self.cal_lbl)

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(220)
        w.setStyleSheet(f"background-color: {CLR_PANEL}; border-right: 1px solid {CLR_BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        lbl = QLabel("BATTERY DATABASE")
        lbl.setObjectName("section")
        lay.addWidget(lbl)

        self.db_list = QListWidget()
        self.db_list.itemClicked.connect(self._load_from_db)
        lay.addWidget(self.db_list)

        self.btn_remove = QPushButton("Remove Selected")
        self.btn_remove.setObjectName("danger")
        self.btn_remove.clicked.connect(self._remove_from_db)
        lay.addWidget(self.btn_remove)

        # ── Calibration DB section ──────────────────────────────────────────
        cal_hdr = QLabel("CALIBRATION DATABASE")
        cal_hdr.setObjectName("section")
        lay.addWidget(cal_hdr)

        self.cal_list = QListWidget()
        self.cal_list.setFixedHeight(160)
        lay.addWidget(self.cal_list)

        self.btn_cal_remove = QPushButton("Remove Cal Entry")
        self.btn_cal_remove.setObjectName("danger")
        self.btn_cal_remove.clicked.connect(self._remove_from_cal_db)
        lay.addWidget(self.btn_cal_remove)

        self.btn_batch_cal = QPushButton("Batch Add to Cal DB...")
        self.btn_batch_cal.clicked.connect(self.batch_add_cal_db)
        lay.addWidget(self.btn_batch_cal)

        return w

    def _build_center_panel(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        # Keep a list of all SignalProxy objects so they are not GC'd
        self._crosshair_proxies: list = []

        # Tab 1: Voltage + Current
        self.plot_vi = pg.GraphicsLayoutWidget()
        self.plot_voltage = self.plot_vi.addPlot(row=0, col=0, title="Pack Voltage (V)")
        self.plot_current = self.plot_vi.addPlot(row=1, col=0, title="Pack Current (A)")
        self._style_plot(self.plot_voltage, "Time (s)", "Voltage (V)")
        self._style_plot(self.plot_current, "Time (s)", "Current (A)")
        self._setup_crosshair(self.plot_voltage, "{:.1f} s", "{:.3f} V")
        self._setup_crosshair(self.plot_current, "{:.1f} s", "{:.3f} A")
        self.plot_vi.ci.layout.setRowStretchFactor(0, 2)
        self.plot_vi.ci.layout.setRowStretchFactor(1, 1)
        self.tabs.addTab(self.plot_vi, "V / I  Overview")

        # Tab 2: ICA
        self.plot_ica_w = pg.GraphicsLayoutWidget()
        self.plot_ica = self.plot_ica_w.addPlot(title="Incremental Capacity Analysis  —  dQ/dV")
        self._style_plot(self.plot_ica, "Voltage (V)", "dQ/dV (mAh/V)")
        self._setup_crosshair(self.plot_ica, "{:.3f} V", "{:.2f}")
        self.tabs.addTab(self.plot_ica_w, "ICA  (dQ/dV)")

        # Tab 3: Cell Balance
        self.plot_cell_w = pg.GraphicsLayoutWidget()
        self.plot_cells = self.plot_cell_w.addPlot(title="Per-Cell Voltage (V)")
        self._style_plot(self.plot_cells, "Time (s)", "Cell Voltage (V)")
        self.plot_cells.addLegend(offset=(-10, 10))
        self._setup_crosshair(self.plot_cells, "{:.1f} s", "{:.4f} V")
        self.tabs.addTab(self.plot_cell_w, "Cell Balance")

        # Tab 4: Segment view
        self.plot_seg_w = pg.GraphicsLayoutWidget()
        self.plot_seg = self.plot_seg_w.addPlot(title="Discharge Segment Detail")
        self._style_plot(self.plot_seg, "Time (s)", "Voltage (V)")
        self._setup_crosshair(self.plot_seg, "{:.1f} s", "{:.3f} V")
        self.tabs.addTab(self.plot_seg_w, "Discharge Segment")

        # Tab 5: Calibration curve
        self.plot_cal_w = pg.GraphicsLayoutWidget()
        self.plot_cal_cap  = self.plot_cal_w.addPlot(row=0, col=0, title="Calibration Curve — Capacity vs SOH")
        self.plot_cal_rint = self.plot_cal_w.addPlot(row=1, col=0, title="Calibration Curve — Rint vs SOH")
        self._style_plot(self.plot_cal_cap,  "SOH (%)", "Capacity (mAh)")
        self._style_plot(self.plot_cal_rint, "SOH (%)", "Rint (mΩ)")
        self._setup_crosshair(self.plot_cal_cap,  "{:.1f} %", "{:.0f} mAh")
        self._setup_crosshair(self.plot_cal_rint, "{:.1f} %", "{:.1f} mΩ")
        self.tabs.addTab(self.plot_cal_w, "Cal Curve")

        # Tab 6: Resistance profile (Rint vs Cap  +  Rint vs Voltage)
        self.plot_rint_w    = pg.GraphicsLayoutWidget()
        self.plot_rint_cap  = self.plot_rint_w.addPlot(row=0, col=0,
                                title="Internal Resistance vs Discharged Capacity")
        self.plot_rint_volt = self.plot_rint_w.addPlot(row=1, col=0,
                                title="Internal Resistance vs Pack Voltage")
        self._style_plot(self.plot_rint_cap,  "Discharged Capacity (mAh)", "Rint (mΩ)")
        self._style_plot(self.plot_rint_volt, "Pack Voltage (V)",           "Rint (mΩ)")
        self._setup_crosshair(self.plot_rint_cap,  "{:.0f} mAh", "{:.1f} mΩ")
        self._setup_crosshair(self.plot_rint_volt, "{:.3f} V",   "{:.1f} mΩ")
        self.plot_rint_w.ci.layout.setRowStretchFactor(0, 1)
        self.plot_rint_w.ci.layout.setRowStretchFactor(1, 1)
        self.tabs.addTab(self.plot_rint_w, "Resistance Profile")

        # Tab 7: Surge Voltage (V_OCV – V_measured)
        self.plot_surge_w    = pg.GraphicsLayoutWidget()
        self.plot_surge_cap  = self.plot_surge_w.addPlot(row=0, col=0,
                                title="Voltage Sag vs Discharged Capacity")
        self.plot_surge_volt = self.plot_surge_w.addPlot(row=1, col=0,
                                title="Voltage Sag vs Pack Voltage")
        self._style_plot(self.plot_surge_cap,  "Discharged Capacity (mAh)", "Voltage Sag (mV)")
        self._style_plot(self.plot_surge_volt, "Pack Voltage (V)",           "Voltage Sag (mV)")
        self._setup_crosshair(self.plot_surge_cap,  "{:.0f} mAh", "{:.1f} mV")
        self._setup_crosshair(self.plot_surge_volt, "{:.3f} V",   "{:.1f} mV")
        self.plot_surge_w.ci.layout.setRowStretchFactor(0, 1)
        self.plot_surge_w.ci.layout.setRowStretchFactor(1, 1)
        self.tabs.addTab(self.plot_surge_w, "Surge Voltage")

        return w

    def _style_plot(self, p: pg.PlotItem, xlabel: str, ylabel: str):
        p.showGrid(x=True, y=True, alpha=0.15)
        p.setLabel("bottom", xlabel, color=CLR_TEXT_DIM)
        p.setLabel("left",   ylabel, color=CLR_TEXT_DIM)
        p.getAxis("bottom").setTextPen(CLR_TEXT_DIM)
        p.getAxis("left").setTextPen(CLR_TEXT_DIM)
        p.setTitle(p.titleLabel.text, color=CLR_TEXT_DIM, size="11pt")
        p.getViewBox().setBackgroundColor(PG_BG)

    def _setup_crosshair(self, plot: pg.PlotItem, fmt_x: str = "{:.3f}", fmt_y: str = "{:.3f}"):
        """Add a mouse-following crosshair and coordinate readout to a PlotItem."""
        vLine = pg.InfiniteLine(angle=90, movable=False,
                                pen=pg.mkPen(color=(200, 200, 200, 80), width=1,
                                             style=Qt.PenStyle.DashLine))
        hLine = pg.InfiniteLine(angle=0, movable=False,
                                pen=pg.mkPen(color=(200, 200, 200, 80), width=1,
                                             style=Qt.PenStyle.DashLine))
        vLine.setZValue(20)
        hLine.setZValue(20)
        vLine.setVisible(False)
        hLine.setVisible(False)
        plot.addItem(vLine, ignoreBounds=True)
        plot.addItem(hLine, ignoreBounds=True)

        coord_item = pg.TextItem("", color=(220, 220, 220), anchor=(0, 1))
        coord_item.setZValue(30)
        coord_item.setVisible(False)
        plot.addItem(coord_item, ignoreBounds=True)

        def on_move(evt):
            pos = evt[0]
            if plot.sceneBoundingRect().contains(pos):
                mp = plot.getViewBox().mapSceneToView(pos)
                vLine.setPos(mp.x())
                hLine.setPos(mp.y())
                vLine.setVisible(True)
                hLine.setVisible(True)
                xr, yr = plot.getViewBox().viewRange()
                coord_item.setPos(xr[0] + (xr[1] - xr[0]) * 0.01,
                                  yr[0] + (yr[1] - yr[0]) * 0.03)
                coord_item.setText(f"  x={fmt_x.format(mp.x())}  y={fmt_y.format(mp.y())}")
                coord_item.setVisible(True)
            else:
                vLine.setVisible(False)
                hLine.setVisible(False)
                coord_item.setVisible(False)

        proxy = pg.SignalProxy(plot.scene().sigMouseMoved, rateLimit=60, slot=on_move)
        self._crosshair_proxies.append(proxy)

    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(280)
        w.setStyleSheet(f"background-color: {CLR_PANEL}; border-left: 1px solid {CLR_BORDER};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(6)

        # SOH header
        soh_lbl = QLabel("ANALYSIS RESULTS")
        soh_lbl.setObjectName("section")
        lay.addWidget(soh_lbl)

        # Big SOH number
        self.soh_big = QLabel("—")
        self.soh_big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.soh_big.setStyleSheet(f"font-size: 52px; font-weight: bold; color: {CLR_ACCENT}; padding: 8px;")
        lay.addWidget(self.soh_big)

        self.condition_lbl = QLabel("LOAD A LOG FILE")
        self.condition_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.condition_lbl.setStyleSheet(f"font-size: 13px; color: {CLR_TEXT_DIM}; letter-spacing: 2px; padding-bottom: 8px;")
        lay.addWidget(self.condition_lbl)

        div = QFrame()
        div.setObjectName("divider")
        lay.addWidget(div)

        # Metric cards
        self.card_soh_cap  = MetricCard("SOH (Capacity)")
        self.card_soh_rint = MetricCard("SOH (Rint)")
        self.card_capacity = MetricCard("Discharge Cap.")
        self.card_fade     = MetricCard("Capacity Fade")
        self.card_rint     = MetricCard("Rint (pack)")
        self.card_imbal    = MetricCard("Max Cell Imbal.")

        for card in [self.card_soh_cap, self.card_soh_rint,
                     self.card_capacity, self.card_fade,
                     self.card_rint, self.card_imbal]:
            lay.addWidget(card)

        self.cal_source_lbl = QLabel("")
        self.cal_source_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 10px; padding: 0 4px;")
        lay.addWidget(self.cal_source_lbl)

        div2 = QFrame()
        div2.setObjectName("divider")
        lay.addWidget(div2)

        # Battery ID / save section
        id_lbl = QLabel("BATTERY ID")
        id_lbl.setObjectName("section")
        lay.addWidget(id_lbl)

        self.battery_id_edit = QLineEdit()
        self.battery_id_edit.setPlaceholderText("e.g. BAT-001 or Serial")
        lay.addWidget(self.battery_id_edit)

        self.btn_save_db = QPushButton("Save to Database")
        self.btn_save_db.setEnabled(False)
        self.btn_save_db.clicked.connect(self.save_to_db)
        lay.addWidget(self.btn_save_db)

        lay.addStretch()

        # File info
        self.file_info_lbl = QLabel("")
        self.file_info_lbl.setWordWrap(True)
        self.file_info_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 10px;")
        lay.addWidget(self.file_info_lbl)

        return w

    # ── Actions ───────────────────────────────────────────────────────────────

    def load_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load BQ40Z80 Log", "", "CSV Files (*.csv);;All Files (*)")
        if not path:
            return
        self._run_analysis(path)

    def _run_analysis(self, filepath: str):
        self.btn_load.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.statusBar().showMessage(f"Analysing: {os.path.basename(filepath)}")

        mode_str = self.mode_combo.currentText()
        mode = "Short" if mode_str == "Short Pulse" else "Full"

        w = AnalysisWorker(filepath, self.baseline, self.cal_db, mode)
        self.worker: AnalysisWorker = w
        w.progress.connect(self._on_progress)
        w.finished.connect(self._on_analysis_done)
        w.error.connect(self._on_analysis_error)
        w.start()

    def _on_progress(self, val: int, msg: str):
        self.progress_bar.setValue(val)
        self.statusBar().showMessage(msg)

    def _on_analysis_error(self, msg: str):
        self.btn_load.setEnabled(True)
        self.progress_bar.setVisible(False)
        QMessageBox.critical(self, "Analysis Error", f"Failed to analyse log:\n\n{msg}")
        self.statusBar().showMessage("Error during analysis.")

    def _on_analysis_done(self, result: dict[str, Any]):
        self.current_result = result  # type: ignore[assignment]
        self.btn_load.setEnabled(True)
        self.progress_bar.setVisible(False)
        self._update_plots(result)
        self._update_metrics(result)
        self.btn_baseline.setEnabled(True)
        self.btn_cal_db.setEnabled(True)
        self.btn_report_pdf.setEnabled(True)
        self.btn_report_html.setEnabled(True)
        self.btn_save_db.setEnabled(True)
        self._update_cal_plot()

        # Safely convert filepath to string before os.path.basename
        f_val = result.get("filepath")
        fpath = str(f_val) if f_val is not None else ""
        fname = os.path.basename(fpath)

        self.file_info_lbl.setText(f"File: {fname}\n{result['timestamp']}")

        # Guard for optional dictionary access
        soh_dict: dict[str, Any] = result.get('soh') or {}
        soh_val_num = soh_dict.get('soh_final_pct')
        cap_val_num = soh_dict.get('capacity_mah')
        rint_val_num = soh_dict.get('rint_mOhm')

        self.statusBar().showMessage(
            f"Analysis complete  |  SOH: {soh_val_num if soh_val_num is not None else '—'} %  |  "
            f"Capacity: {cap_val_num if cap_val_num is not None else '—'} mAh  |  "
            f"Rint: {rint_val_num if rint_val_num is not None else '—'} mΩ")

    def _update_plots(self, result: dict[str, Any]):
        df_obj   = result.get("df")
        segs = result.get("segments")
        
        # safely handle types
        if df_obj is None or not isinstance(df_obj, pd.DataFrame):
            return
            
        t    = df_obj["time_s"].values
        V    = df_obj["voltage_V"].values
        I    = df_obj["current_A"].values

        # ── V / I overview ──
        self.plot_voltage.clear()
        self.plot_current.clear()
        self.plot_voltage.plot(t, V, pen=pg.mkPen(CLR_ACCENT, width=1.5))
        self.plot_current.plot(t, I, pen=pg.mkPen(CLR_ACCENT2, width=1.5))

        # Shade discharge region
        md = () if segs is None else segs.get("main_discharge", ())
        if md and len(md) == 2:
            s, e = md
            t_s, t_e = t[s], t[e]
            for p in [self.plot_voltage, self.plot_current]:
                region = pg.LinearRegionItem(
                    [t_s, t_e], brush=pg.mkBrush(0, 180, 216, 20),
                    pen=pg.mkPen(CLR_ACCENT, width=0.5, style=Qt.PenStyle.DotLine),
                    movable=False)
                p.addItem(region)

        # ── ICA ──
        self.plot_ica.clear()
        ica_V    = result["ica_V"]
        ica_dQdV = result["ica_dQdV"]
        if len(ica_V) > 0:
            self.plot_ica.plot(ica_V, ica_dQdV,
                               pen=pg.mkPen(CLR_GREEN, width=2))

            # Overlay baseline ICA if stored
            b_ica = self.baseline.get("ica_V")
            b_dqd = self.baseline.get("ica_dQdV")
            if b_ica and b_dqd:
                self.plot_ica.plot(
                    np.array(b_ica), np.array(b_dqd),
                    pen=pg.mkPen(CLR_TEXT_DIM, width=1.5,
                                 style=Qt.PenStyle.DashLine),
                    name="Baseline")

        # ── Cell balance ──
        self.plot_cells.clear()
        for i in range(1, 7):
            col = f"cell{i}_V"
            if col in df_obj.columns and not df_obj[col].isna().all():
                self.plot_cells.plot(
                    t, df_obj[col].values,
                    pen=pg.mkPen(CLR_CELL_COLORS[i-1], width=1.5),
                    name=f"C{i}")

        # ── Discharge segment detail ──
        self.plot_seg.clear()
        if md and len(md) == 2:
            s, e = md
            sub = df_obj.iloc[s:e+1]
            self.plot_seg.plot(
                sub["time_s"].values,
                sub["voltage_V"].values,
                pen=pg.mkPen(CLR_ACCENT, width=2))
            # Rint annotation at pulse start
            rint_val = result.get("Rint_mOhm")
            if rint_val and not np.isnan(rint_val):
                txt = pg.TextItem(
                    f"Rint ≈ {rint_val:.1f} mΩ",
                    color=CLR_ACCENT2, anchor=(0, 1))
                self.plot_seg.addItem(txt)
                txt.setPos(sub["time_s"].iloc[2], sub["voltage_V"].iloc[2])

        # ── Resistance profile ──
        self.plot_rint_cap.clear()
        self.plot_rint_volt.clear()
        rQ  = result.get("rint_Q")
        rVa = result.get("rint_V_arr")
        rP  = result.get("rint_profile")
        if rQ is not None and len(rQ) > 0:
            self.plot_rint_cap.plot(
                rQ, rP,
                pen=pg.mkPen(CLR_ACCENT2, width=1.5),
                name="Rint profile")
            # Mark onset Rint (from step estimate) as a reference dot
            rint_val = result.get("Rint_mOhm")
            if rint_val and not np.isnan(rint_val):
                self.plot_rint_cap.addItem(
                    pg.ScatterPlotItem(
                        x=[rQ[0]], y=[rint_val],
                        pen=pg.mkPen(CLR_RED, width=2),
                        brush=pg.mkBrush(CLR_RED), size=10, symbol='o'))
                onset_txt = pg.TextItem(
                    f"onset  {rint_val:.1f} mΩ", color=CLR_RED, anchor=(0, 1))
                self.plot_rint_cap.addItem(onset_txt)
                onset_txt.setPos(rQ[0], rint_val)
        if rVa is not None and rP is not None and len(rVa) > 0:
            # Sort by voltage (discharge goes high → low, plot left → right)
            sort_idx = np.argsort(rVa)
            self.plot_rint_volt.plot(
                rVa[sort_idx], rP[sort_idx],
                pen=pg.mkPen(CLR_ACCENT, width=1.5),
                name="Rint vs V")
            rint_val = result.get("Rint_mOhm")
            if rint_val and not np.isnan(rint_val):
                self.plot_rint_volt.addItem(
                    pg.InfiniteLine(
                        pos=rint_val, angle=0,
                        pen=pg.mkPen(CLR_RED, width=1,
                                     style=Qt.PenStyle.DashLine),
                        label=f"onset {rint_val:.1f} mΩ",
                        labelOpts={"color": CLR_RED, "position": 0.9}))

        # ── Surge Voltage (V_OCV – V_measured) ──────────────────────────────
        self.plot_surge_cap.clear()
        self.plot_surge_volt.clear()
        sQ  = result.get("surge_Q")
        sVa = result.get("surge_V_arr")
        sM  = result.get("surge_mV")
        if sQ is not None and len(sQ) > 0:
            self.plot_surge_cap.plot(
                sQ, sM,
                pen=pg.mkPen(CLR_GREEN, width=1.5),
                name="Voltage sag")
            max_surge = float(np.max(sM))
            self.plot_surge_cap.addItem(
                pg.InfiniteLine(
                    pos=max_surge, angle=0,
                    pen=pg.mkPen(CLR_RED, width=1, style=Qt.PenStyle.DashLine),
                    label=f"max  {max_surge:.1f} mV",
                    labelOpts={"color": CLR_RED, "position": 0.85}))
        if sVa is not None and sM is not None and len(sVa) > 0:
            sort_idx = np.argsort(sVa)
            self.plot_surge_volt.plot(
                sVa[sort_idx], sM[sort_idx],
                pen=pg.mkPen(CLR_YELLOW, width=1.5),
                name="Sag vs V")
            max_surge = float(np.max(sM))
            self.plot_surge_volt.addItem(
                pg.InfiniteLine(
                    pos=max_surge, angle=0,
                    pen=pg.mkPen(CLR_RED, width=1, style=Qt.PenStyle.DashLine),
                    label=f"max  {max_surge:.1f} mV",
                    labelOpts={"color": CLR_RED, "position": 0.85}))

    def _update_metrics(self, result: dict):
        soh  = result["soh"]
        cs   = result["cell_stats"]
        soh_f = soh.get("soh_final_pct")
        cond  = soh.get("condition", "UNKNOWN")
        cond_c = soh.get("condition_color", CLR_TEXT_DIM)

        self.soh_big.setText(f"{soh_f:.1f}%" if soh_f else "—")
        self.soh_big.setStyleSheet(
            f"font-size: 52px; font-weight: bold; color: {cond_c}; padding: 8px;")
        self.condition_lbl.setText(cond)
        self.condition_lbl.setStyleSheet(
            f"font-size: 13px; color: {cond_c}; letter-spacing: 2px; padding-bottom: 8px;")

        if self.mode_combo.currentText() == "Short Pulse":
            self.card_capacity.lbl.setText("EST. FULL CAP")
            self.card_soh_cap.lbl.setText("EST. SOH (CAP)")
        else:
            self.card_capacity.lbl.setText("DISCHARGE CAP.")
            self.card_soh_cap.lbl.setText("SOH (CAPACITY)")

        soc_cap = soh.get("soh_cap_pct")
        self.card_soh_cap.set_value(
            f"{soc_cap:.1f} %" if soc_cap else "N/A",
            CLR_GREEN if (soc_cap or 0) >= 80 else CLR_YELLOW)

        soh_r = soh.get("soh_rint_pct")
        self.card_soh_rint.set_value(
            f"{soh_r:.1f} %" if soh_r else "N/A",
            CLR_GREEN if (soh_r or 0) >= 80 else CLR_YELLOW)

        cap = soh.get("capacity_mah")
        self.card_capacity.set_value(
            f"{cap:,.0f} mAh" if cap else "N/A", CLR_ACCENT)

        fade = soh.get("capacity_fade_pct")
        self.card_fade.set_value(
            f"{fade:.1f} %" if fade is not None else "N/A",
            CLR_GREEN if (fade or 100) < 15 else CLR_YELLOW)

        rint = soh.get("rint_mOhm")
        self.card_rint.set_value(
            f"{rint:.1f} mΩ" if rint else "N/A", CLR_ACCENT2)

        imbal = cs.get("max_imbalance_mV")
        self.card_imbal.set_value(
            f"{imbal:.0f} mV" if imbal is not None else "N/A",
            CLR_GREEN if (imbal or 999) < 30 else CLR_YELLOW)

        cal_src = result["soh"].get("rint_cal_source")
        cal_pts = result["soh"].get("rint_cal_points", 0)
        if cal_src == "calibration_db":
            self.cal_source_lbl.setText(f"Rint SOH: calibrated ({cal_pts} pts)")
            self.cal_source_lbl.setStyleSheet(f"color: #e040fb; font-size: 10px; padding: 0 4px;")
        elif self.baseline:
            self.cal_source_lbl.setText("Rint SOH: single baseline")
            self.cal_source_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 10px; padding: 0 4px;")
        else:
            self.cal_source_lbl.setText("Rint SOH: no reference set")
            self.cal_source_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 10px; padding: 0 4px;")

    def set_baseline(self):
        if not self.current_result:
            return
        r: dict[str, Any] = self.current_result  # type: ignore[assignment]
        bid = self.battery_id_edit.text().strip() or "baseline"

        rint_raw = r.get("Rint_mOhm")
        rint_f = float(rint_raw) if rint_raw is not None and not np.isnan(float(rint_raw)) else None
        ica_v   = r.get("ica_V", [])
        ica_dq  = r.get("ica_dQdV", [])

        b: dict[str, Any] = {
            "battery_id":     bid,
            "timestamp":      r.get("timestamp", ""),
            "filepath":       os.path.basename(str(r.get("filepath", ""))),
            "capacity_mah":   r.get("Q_mah"),
            "rint_mOhm":      rint_f,
            "ica_V":          ica_v.tolist() if hasattr(ica_v, "tolist") and len(ica_v) > 0 else [],
            "ica_dQdV":       ica_dq.tolist() if hasattr(ica_dq, "tolist") and len(ica_dq) > 0 else [],
        }
        self._save_baseline(b)
        self._update_baseline_label()
        cap_str = f"{b['capacity_mah']:.0f} mAh" if isinstance(b.get('capacity_mah'), (int, float)) else "N/A"
        QMessageBox.information(self, "Baseline Set",
            f"Baseline saved.\n\nCapacity: {cap_str}\n"
            f"Rint: {b['rint_mOhm']} mΩ\n\nAll future SOH calculations will use this reference.")

    def _update_baseline_label(self):
        if self.baseline:
            bid = self.baseline.get("battery_id", "—")
            cap = self.baseline.get("capacity_mah", "—")
            r   = self.baseline.get("rint_mOhm", "—")
            self.baseline_lbl.setText(
                f"Baseline: {bid}  |  {cap:.0f} mAh  |  {r} mΩ" if isinstance(cap, float)
                else f"Baseline: {bid}")
        else:
            self.baseline_lbl.setText("No baseline set — load & set a reference battery first")

    def save_to_db(self):
        if not self.current_result:
            return
        bid = self.battery_id_edit.text().strip()
        if not bid:
            QMessageBox.warning(self, "Battery ID Required",
                "Please enter a battery ID before saving.")
            return
        r: dict[str, Any] = self.current_result  # type: ignore[assignment]
        soh: dict[str, Any] = r.get("soh") or {}
        cell_stats: dict[str, Any] = r.get("cell_stats") or {}
        entry: dict[str, Any] = {
            "battery_id":     bid,
            "timestamp":      r.get("timestamp", ""),
            "filepath":       os.path.basename(str(r.get("filepath", ""))),
            "soh_final_pct":  soh.get("soh_final_pct"),
            "soh_cap_pct":    soh.get("soh_cap_pct"),
            "soh_rint_pct":   soh.get("soh_rint_pct"),
            "capacity_mah":   soh.get("capacity_mah"),
            "capacity_fade_pct": soh.get("capacity_fade_pct"),
            "rint_mOhm":      soh.get("rint_mOhm"),
            "condition":      soh.get("condition"),
            "max_imbalance_mV": cell_stats.get("max_imbalance_mV"),
        }
        self.battery_db[bid] = entry
        self._save_db()
        self._refresh_db_list()
        self.statusBar().showMessage(f"Saved {bid} to database.")

    def _refresh_db_list(self):
        self.db_list.clear()
        for bid, entry in self.battery_db.items():
            soh  = entry.get("soh_final_pct", "?")
            cond = entry.get("condition", "?")
            item = QListWidgetItem(f"{bid}\n{soh}%  |  {cond}")
            cond_c = {"GOOD": CLR_GREEN, "FAIR": CLR_YELLOW,
                      "DEGRADED": CLR_ACCENT2, "REPLACE": CLR_RED}.get(cond, CLR_TEXT_DIM)
            item.setForeground(QColor(cond_c))
            item.setData(Qt.ItemDataRole.UserRole, bid)
            self.db_list.addItem(item)

    def _load_from_db(self, item: QListWidgetItem):
        bid   = item.data(Qt.ItemDataRole.UserRole)
        entry = self.battery_db.get(bid, {})
        if entry:
            self.battery_id_edit.setText(bid)
            info = (f"Battery: {bid}\n"
                    f"SOH: {entry.get('soh_final_pct')}%\n"
                    f"Capacity: {entry.get('capacity_mah')} mAh\n"
                    f"Condition: {entry.get('condition')}\n"
                    f"Last analysed: {entry.get('timestamp','?')}")
            self.statusBar().showMessage(info)

    def _remove_from_db(self):
        item = self.db_list.currentItem()
        if not item:
            return
        bid = item.data(Qt.ItemDataRole.UserRole)
        if bid in self.battery_db:
            self.battery_db.pop(bid, None)  # type: ignore[arg-type]
            self._save_db()
            self._refresh_db_list()
            self.statusBar().showMessage(f"Removed {bid} from database.")

    def save_to_cal_db(self):
        if not self.current_result:
            return
        r: dict[str, Any] = self.current_result  # type: ignore[assignment]
        soh: dict[str, Any] = r.get("soh") or {}
        bid = self.battery_id_edit.text().strip()
        cap_raw = soh.get("capacity_mah") or 0.0
        cap = float(cap_raw)
        rint_raw = soh.get("rint_mOhm")
        rint = float(rint_raw) if rint_raw is not None else None

        dlg = CalDbDialog(bid, cap, rint or 0.0, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        final_bid = dlg.id_edit.text().strip() or bid or "CAL-UNKNOWN"
        try:
            cycles = int(dlg.cycle_edit.text().strip()) if dlg.cycle_edit.text().strip() else None
        except ValueError:
            cycles = None

        ts_raw = str(r.get("timestamp", ""))
        fp_raw = str(r.get("filepath", ""))
        cell_stats: dict[str, Any] = r.get("cell_stats") or {}

        entry: dict[str, Any] = {
            "battery_id":            final_bid,
            "date_tested":           ts_raw[:10],  # type: ignore[index]
            "timestamp":             ts_raw,
            "cycle_count":           cycles,
            "measured_capacity_mah": round(cap, 1),  # type: ignore[call-overload]
            "measured_rint_mohm":    round(rint, 2) if rint is not None else None,  # type: ignore[call-overload]
            "soh_percent":           dlg.soh_pct,
            "cell_stats":            cell_stats,
            "csv_filename":          os.path.basename(fp_raw),
            "notes":                 dlg.notes_edit.text().strip(),
        }

        # Key = id + date so same battery can have multiple entries over time
        key = f"{final_bid}_{ts_raw[:10]}"  # type: ignore[index]
        self.cal_db[key] = entry
        self._save_cal_db()
        self._refresh_cal_list()

        n = len(self.cal_db)
        if n >= 2:
            msg = (f"Calibration entry saved  ({n} total).\n"
                   "Rint interpolation is now ACTIVE — re-analyse a battery to use the updated curve.")
        else:
            msg = f"Calibration entry saved  ({n} total).\nAdd 1 more entry to activate Rint interpolation."
        QMessageBox.information(self, "Calibration DB Updated", msg)
        self.statusBar().showMessage(f"Cal DB: {n} entries.")

    def _refresh_cal_list(self):
        self.cal_list.clear()
        for key, entry in self.cal_db.items():
            soh    = entry.get("soh_percent", "?")
            cap    = entry.get("measured_capacity_mah", "?")
            cycles = entry.get("cycle_count", "?")
            item   = QListWidgetItem(
                f"{entry.get('battery_id', key)}\n"
                f"SOH {soh}%  |  {cap} mAh  |  {cycles} cyc")
            item.setForeground(QColor("#e040fb"))
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.cal_list.addItem(item)
        self._update_cal_label()
        self._update_cal_plot()

    def _update_cal_label(self):
        n = len(self.cal_db)
        if n == 0:
            self.cal_lbl.setText("Cal DB: empty")
            self.cal_lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; padding: 0 8px; font-size: 11px;")
        elif n == 1:
            self.cal_lbl.setText(f"Cal DB: {n} entry — need ≥2 for interpolation")
            self.cal_lbl.setStyleSheet(f"color: {CLR_YELLOW}; padding: 0 8px; font-size: 11px;")
        else:
            self.cal_lbl.setText(f"Cal DB: {n} entries — Rint interp ACTIVE")
            self.cal_lbl.setStyleSheet(f"color: #e040fb; padding: 0 8px; font-size: 11px;")

    def _remove_from_cal_db(self):
        item = self.cal_list.currentItem()
        if not item:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key in self.cal_db:
            self.cal_db.pop(key, None)  # type: ignore[arg-type]
            self._save_cal_db()
            self._refresh_cal_list()
            self.statusBar().showMessage(f"Removed calibration entry: {key}")

    def batch_add_cal_db(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select Logs for Batch Calibration", "", "CSV Files (*.csv);;All Files (*)")
        if not paths:
            return

        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.statusBar().showMessage(f"Batch processing {len(paths)} files...")
        
        self.btn_batch_cal.setEnabled(False)
        self.batch_worker = BatchCalWorker(paths)
        if self.batch_worker is not None:
            self.batch_worker.progress.connect(self._on_progress)
            self.batch_worker.finished.connect(self._on_batch_cal_done)
            self.batch_worker.start()

    def _on_batch_cal_done(self, successes: list[dict[str, Any]], errors: list[str]):
        self.progress_bar.setVisible(False)
        self.btn_batch_cal.setEnabled(True)
        self.statusBar().showMessage(f"Batch complete. {len(successes)} succeeded, {len(errors)} failed.")
        
        added_count = 0
        for res in successes:
            bid = str(os.path.splitext(os.path.basename(str(res["filepath"])))[0])
            cap = res.get("Q_mah")
            rint = res.get("Rint_mOhm")
            
            cap_val = float(str(cap)) if cap is not None else 0.0
            rint_val = float(str(rint)) if rint is not None else 0.0

            q_mah = float(PACK_RATED_MAH)
            soh_raw = (cap_val / q_mah) * 100.0 if q_mah > 0 else 0.0
            soh_pct = round(soh_raw, 1) if cap is not None else 0.0  # type: ignore[call-overload]

            ts_obj = res.get("timestamp")
            ts_val = str(ts_obj) if ts_obj is not None else ""
            date_val = ts_val[:10]  # type: ignore[index]

            f_obj = res.get("filepath")
            f_val = str(f_obj) if f_obj is not None else ""

            entry: dict[str, Any] = {
                "battery_id":            bid,
                "date_tested":           date_val,
                "timestamp":             ts_val,
                "cycle_count":           None,
                "measured_capacity_mah": round(cap_val, 1) if cap is not None else None,  # type: ignore[call-overload]
                "measured_rint_mohm":    round(rint_val, 2) if rint is not None and not np.isnan(rint_val) else None,  # type: ignore[call-overload]
                "soh_percent":           soh_pct,
                "cell_stats":            res.get("cell_stats"),
                "csv_filename":          os.path.basename(f_val),
                "notes":                 "Batch import",
            }
            key = f"{bid}_{res['timestamp'][:10]}"
            self.cal_db[key] = entry
            added_count += 1
            
        if added_count > 0:
            self._save_cal_db()
            self._refresh_cal_list()
            
        msg = f"Successfully added {added_count} entries to calibration database."
        if errors:
            err_list: list[str] = [str(err) for err in errors]
            
            # Use explicit iterator construction to avoid pyre type constraints on list/string slices!
            err_head: list[str] = []
            max_idx = min(5, len(err_list))
            for idx in range(max_idx):
                err_head.append(err_list[idx])
            
            err_str = "\\n".join(err_head)
            msg += f"\n\nFailed to process {len(err_list)} files:\n{err_str}"
            if len(err_list) > 5:
                msg += f"\n... and {len(err_list) - 5} more."
                
        QMessageBox.information(self, "Batch Import Complete", msg)

    def _update_cal_plot(self):
        self.plot_cal_cap.clear()
        self.plot_cal_rint.clear()

        entries = [e for e in self.cal_db.values() if e.get("soh_percent")]
        if not entries:
            return

        # Capacity curve
        cap_entries = [(e["soh_percent"], e["measured_capacity_mah"])
                       for e in entries if e.get("measured_capacity_mah")]
        if cap_entries:
            cap_entries.sort()
            xs, ys = zip(*cap_entries)
            self.plot_cal_cap.addItem(
                pg.ScatterPlotItem(x=list(xs), y=list(ys),
                                   pen=pg.mkPen(None),
                                   brush=pg.mkBrush(CLR_GREEN), size=10, symbol='o'))
            if len(cap_entries) >= 2:
                self.plot_cal_cap.plot(list(xs), list(ys),
                                       pen=pg.mkPen(CLR_GREEN, width=1,
                                                    style=Qt.PenStyle.DashLine))

        # Rint curve
        rint_entries = [(e["soh_percent"], e["measured_rint_mohm"])
                        for e in entries if e.get("measured_rint_mohm")]
        if rint_entries:
            rint_entries.sort()
            xs, ys = zip(*rint_entries)
            self.plot_cal_rint.addItem(
                pg.ScatterPlotItem(x=list(xs), y=list(ys),
                                   pen=pg.mkPen(None),
                                   brush=pg.mkBrush(CLR_ACCENT2), size=10, symbol='o'))
            if len(rint_entries) >= 2:
                self.plot_cal_rint.plot(list(xs), list(ys),
                                        pen=pg.mkPen(CLR_ACCENT2, width=1,
                                                     style=Qt.PenStyle.DashLine))

        # Overlay current battery measurement as crosshair marker
        current = self.current_result
        if current:
            soh_obj = current.get("soh", {})
            cur_soh  = soh_obj.get("soh_final_pct")
            cur_cap  = soh_obj.get("capacity_mah")
            cur_rint = soh_obj.get("rint_mOhm")
            if cur_soh and cur_cap:
                self.plot_cal_cap.addItem(
                    pg.ScatterPlotItem(x=[cur_soh], y=[cur_cap],
                                       pen=pg.mkPen(CLR_ACCENT, width=2),
                                       brush=pg.mkBrush(0, 0, 0, 0),
                                       size=14, symbol='x'))
            if cur_soh and cur_rint:
                self.plot_cal_rint.addItem(
                    pg.ScatterPlotItem(x=[cur_soh], y=[cur_rint],
                                       pen=pg.mkPen(CLR_ACCENT, width=2),
                                       brush=pg.mkBrush(0, 0, 0, 0),
                                       size=14, symbol='x'))

    def export_pdf(self):
        if not self.current_result:
            return
        bid  = self.battery_id_edit.text().strip() or "battery"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save PDF Report", f"SOH_Report_{bid}.pdf", "PDF Files (*.pdf)")
        if not path:
            return
        result: dict[str, Any] = self.current_result  # type: ignore[assignment]
        try:
            generate_pdf_report(result, bid, path)
            QMessageBox.information(self, "Report Saved", f"PDF report saved:\n{path}")
        except Exception as ex:
            QMessageBox.critical(self, "Export Error", str(ex))

    def export_html(self):
        if not self.current_result:
            return
        bid  = self.battery_id_edit.text().strip() or "battery"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save HTML Report", f"SOH_Report_{bid}.html", "HTML Files (*.html)")
        if not path:
            return
        try:
            result: dict[str, Any] = self.current_result  # type: ignore[assignment]
            generate_html_report(result, bid, path)
            QMessageBox.information(self, "Report Saved", f"HTML report saved:\n{path}")
        except Exception as ex:
            QMessageBox.critical(self, "Export Error", str(ex))


# ─── Entry Point ──────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    window = SOHMainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
