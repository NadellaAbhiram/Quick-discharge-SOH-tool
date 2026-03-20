"""
ica_engine.py — Incremental Capacity Analysis (ICA) for P42A 6s3p pack.

Uses cellpy.utils.ica.dqdv_np for smoothed dQ/dV computation.
Accepts a discharge segment DataFrame from soh_engine.get_discharge_segment().

Outputs:
  - Smoothed dQ/dV curve (voltage, dqdv arrays)
  - Peak table: position (V), amplitude, area
  - ICA degradation features for use as additional GPR inputs

P42A NMC 21700 expected dQ/dV peaks (discharge, per cell):
  Peak A: ~3.65–3.75 V  (main NMC plateau — most sensitive to capacity fade)
  Peak B: ~4.00–4.10 V  (upper NMC transition — sensitive to Li-plating / SEI)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from config import CUTOFF_V_CELL, N_SERIES

# P42A observed peak voltage windows (per cell, V) — calibrated from 8 real tests
# Peak A: main NMC plateau — observed 3.75–3.82 V (shifts down with aging)
# Peak B: upper NMC transition — observed 3.87–4.13 V (shifts down with aging)
_PEAK_A_WINDOW = (3.60, 3.85)
_PEAK_B_WINDOW = (3.85, 4.20)


@dataclass
class ICAResult:
    # ── Curve arrays (ready for plotting) ─────────────────────────────────
    voltage:   np.ndarray = field(default_factory=lambda: np.array([]))  # V/cell
    dqdv:      np.ndarray = field(default_factory=lambda: np.array([]))  # mAh/V

    # ── Peak A (main NMC plateau ~3.65–3.75 V) ────────────────────────────
    peak_a_v:      Optional[float] = None   # peak voltage (V/cell)
    peak_a_amp:    Optional[float] = None   # peak amplitude (mAh/V)
    peak_a_area:   Optional[float] = None   # area under peak (mAh) — proportional to capacity

    # ── Peak B (upper transition ~4.00–4.10 V) ────────────────────────────
    peak_b_v:      Optional[float] = None
    peak_b_amp:    Optional[float] = None
    peak_b_area:   Optional[float] = None

    # ── Derived degradation features ──────────────────────────────────────
    peak_ratio:    Optional[float] = None   # peak_a_amp / peak_b_amp — rises as cell degrades
    total_area:    Optional[float] = None   # integral of |dQ/dV| across full curve (mAh)

    notes: list[str] = field(default_factory=list)


def _find_peak_in_window(
    v: np.ndarray,
    dqdv: np.ndarray,
    v_low: float,
    v_high: float,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Find the dominant peak (max amplitude) within a voltage window.
    Returns (v_peak, amplitude, area). All None if window has < 3 points.
    """
    mask = (v >= v_low) & (v <= v_high)
    if mask.sum() < 3:
        return None, None, None

    v_win    = v[mask]
    dqdv_win = dqdv[mask]

    idx_max  = int(np.argmax(dqdv_win))
    v_peak   = float(v_win[idx_max])
    amp      = float(dqdv_win[idx_max])

    # Trapezoid integration — area in mAh (dQ/dV × dV = dQ)
    area = float(np.trapz(np.maximum(dqdv_win, 0.0), v_win))

    return v_peak, amp, area


def compute_ica(
    seg: pd.DataFrame,
    voltage_resolution: float = 0.005,   # V — interpolation grid spacing
    voltage_fwhm: float = 0.008,         # V — Gaussian smoothing width
) -> ICAResult:
    """
    Compute the ICA (dQ/dV) curve for a discharge segment.

    Parameters
    ----------
    seg              : discharge segment DataFrame from soh_engine.get_discharge_segment()
                       Must have columns: Vcell_avg (V/cell), cum_mAh (pack mAh)
    voltage_resolution: interpolation grid step in V (default 5 mV)
    voltage_fwhm     : Gaussian post-smoothing FWHM in V (default 8 mV)
                       Larger = smoother but smears narrow peaks.
                       P42A NMC peaks are broad — 8 mV is appropriate.

    Returns
    -------
    ICAResult with curve arrays and peak table.
    """
    from cellpy.utils import ica as cellpy_ica

    result = ICAResult()

    # ── Prepare arrays ────────────────────────────────────────────────────
    # ICA works on V/cell vs cumulative capacity.
    # Clip to valid voltage range and remove duplicate voltages.
    v_cell  = seg["Vcell_avg"].values.copy()          # V/cell (already computed)
    q_mah   = seg["cum_mAh"].values.copy()            # pack mAh (cumulative)

    # Remove rows where voltage is below cutoff (over-discharge noise)
    valid   = v_cell >= CUTOFF_V_CELL
    v_cell  = v_cell[valid]
    q_mah   = q_mah[valid]

    if len(v_cell) < 20:
        result.notes.append("WARN: ICA requires at least 20 discharge samples — skipped.")
        return result

    # ICA is computed on the discharge curve: voltage decreasing, capacity increasing.
    # cellpy dqdv_np expects voltage and capacity as 1D arrays.
    # Discharge: voltage goes high→low, capacity goes 0→Q_max.
    # We pass voltage in discharge order (decreasing) — cellpy handles orientation.
    try:
        v_out, dqdv_out = cellpy_ica.dqdv_np(
            voltage            = v_cell,
            capacity           = q_mah,
            voltage_resolution = voltage_resolution,
            voltage_fwhm       = voltage_fwhm,
            pre_smoothing      = True,
            post_smoothing     = True,
            post_normalization = False,   # keep units as mAh/V (not normalised)
        )
    except Exception as e:
        result.notes.append(f"WARN: ICA computation failed — {e}")
        return result

    if v_out is None or len(v_out) < 5:
        result.notes.append("WARN: ICA returned empty curve.")
        return result

    v_arr    = np.asarray(v_out,    dtype=float)
    dqdv_arr = np.asarray(dqdv_out, dtype=float)

    # Replace NaN/inf with 0
    dqdv_arr = np.where(np.isfinite(dqdv_arr), dqdv_arr, 0.0)

    # Discharge data: dV < 0, dQ > 0  →  dQ/dV < 0.
    # Negate so peaks are positive (standard battery literature convention).
    if dqdv_arr.mean() < 0:
        dqdv_arr = -dqdv_arr

    result.voltage = v_arr
    result.dqdv    = dqdv_arr

    # ── Total area ────────────────────────────────────────────────────────
    result.total_area = round(float(np.trapz(np.maximum(dqdv_arr, 0.0), v_arr)), 1)

    # ── Peak A (main NMC plateau) ─────────────────────────────────────────
    pa_v, pa_amp, pa_area = _find_peak_in_window(v_arr, dqdv_arr, *_PEAK_A_WINDOW)
    if pa_v is not None:
        result.peak_a_v    = round(pa_v,   3)
        result.peak_a_amp  = round(pa_amp, 1)
        result.peak_a_area = round(pa_area, 1)
    else:
        result.notes.append("INFO: Peak A not detected in 3.50–3.85 V window.")

    # ── Peak B (upper transition) ─────────────────────────────────────────
    pb_v, pb_amp, pb_area = _find_peak_in_window(v_arr, dqdv_arr, *_PEAK_B_WINDOW)
    if pb_v is not None:
        result.peak_b_v    = round(pb_v,   3)
        result.peak_b_amp  = round(pb_amp, 1)
        result.peak_b_area = round(pb_area, 1)
    else:
        result.notes.append("INFO: Peak B not detected in 3.85–4.20 V window.")

    # ── Peak ratio ────────────────────────────────────────────────────────
    if pa_amp and pb_amp and pb_amp > 0:
        result.peak_ratio = round(pa_amp / pb_amp, 3)

    # ── Degradation note ──────────────────────────────────────────────────
    if pa_v is not None:
        if pa_v < 3.77:
            result.notes.append(
                f"INFO: Peak A at {result.peak_a_v} V — shifted low "
                "(healthy P42A: 3.80 V). Indicates capacity fade."
            )

    return result


def ica_summary(ica: ICAResult) -> str:
    """Single-line summary string for display in UI or reports."""
    parts = []
    if ica.peak_a_v is not None:
        parts.append(f"PeakA={ica.peak_a_v:.3f}V ({ica.peak_a_amp:.0f} mAh/V)")
    if ica.peak_b_v is not None:
        parts.append(f"PeakB={ica.peak_b_v:.3f}V ({ica.peak_b_amp:.0f} mAh/V)")
    if ica.peak_ratio is not None:
        parts.append(f"A/B ratio={ica.peak_ratio:.2f}")
    if ica.total_area is not None:
        parts.append(f"Total area={ica.total_area:.0f} mAh")
    return "  |  ".join(parts) if parts else "ICA: no peaks detected"
