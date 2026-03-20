"""
soh_engine.py --P42A 6s3p SOH estimation engine.

Two estimation modes:
  1. Full-cycle Coulomb counting  --gold standard, needs complete discharge to cutoff
  2. Short-window (10–15 min)    --from partial discharge, works with variable current

See CLAUDE.md for full algorithm rationale and known bugs that were fixed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from config import (
    CELL_COLS,
    CUTOFF_V_CELL,
    DESIGN_CAP_mAh,
    GPR_TRAINING_DATA,
    N_PARALLEL,
    P42A_OCV_SOC,
    P42A_RDC_SOC_NORM,
    SOH_REGRESSION_COEFFS,
    SOH_TRAIN_RANGE,
    SURGE_AVG,
    SURGE_SKIP,
    TEMP_COL,
    TEMP_VALID_RANGE,
)

try:
    import sklearn
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import Matern, WhiteKernel
    _SKLEARN_AVAILABLE = True
except ImportError:
    _SKLEARN_AVAILABLE = False

# ─── GPR model (fitted lazily on first call) ───────────────────────────────
_gpr_model: Optional["GaussianProcessRegressor"] = None  # type: ignore[type-arg]


def _build_gpr() -> "GaussianProcessRegressor":
    """
    Fit a Gaussian Process Regressor on the P42A training data.

    Feature: R_dc_norm — each training R_dc corrected to its 50 % SOC
    equivalent via the P42A_RDC_SOC_NORM table (25 °C column, since all
    training packs were measured at room temperature).

    Using the SOC-normalised feature instead of raw R_dc removes the ~5–10 %
    SOC bias so the GPR learns only the SOH→R_dc relationship.  During
    inference the same normalisation is applied before calling predict(), so
    the model produces consistent SOH estimates regardless of the SOC at which
    a partial discharge log was captured.

    Kernel: Matern(ν=1.5) captures battery degradation smoothness; WhiteKernel
    models measurement noise.  Returns calibrated (mean, std) per prediction.
    """
    import numpy as np
    X = np.array([[d["R_dc_norm"]] for d in GPR_TRAINING_DATA])
    y = np.array([d["SOH"]        for d in GPR_TRAINING_DATA])

    kernel = Matern(length_scale=20.0, length_scale_bounds=(5.0, 200.0), nu=1.5) \
           + WhiteKernel(noise_level=4.0, noise_level_bounds=(0.1, 25.0))

    gpr = GaussianProcessRegressor(
        kernel=kernel,
        n_restarts_optimizer=10,
        normalize_y=True,
    )
    gpr.fit(X, y)
    return gpr

# ─── Result dataclasses ────────────────────────────────────────────────────


@dataclass
class SurgeResult:
    R_dc_cell_mOhm: float         # DC internal resistance per cell
    dV_surge_mV:    float         # OCV - V_loaded per cell (mV)
    I_stable_A:     float         # stable discharge current magnitude (A)
    V_loaded_cell:  float         # stable loaded cell voltage (V)
    V_ocv_cell:     float         # pre-discharge OCV per cell (V)


@dataclass
class WindowFeatures:
    V_ocv_start:    float         # pre-discharge OCV (V/cell)
    R_dc_cell_mOhm: float
    dV_mV:          float         # total OCV drop in window (mV)
    dV_dAh:         float         # dV/dAh raw (mV/pack-mAh)
    Q_win_mAh:      float         # charge extracted in window (pack mAh)
    V_at_300mAh:    float = math.nan
    V_at_500mAh:    float = math.nan
    # SOC-normalised features --used for IDW, valid at any starting SOC
    dV_dAh_norm:    float = math.nan  # dV_dAh / OCV_slope --removes curve-steepness bias
    delta_V_500_mV: float = math.nan  # (V_ocv_start - V@500mAh)*1000 --relative drop
    soc_start_pct:  float = math.nan  # estimated SOC at test start (%)
    confidence:     str = "LOW"   # "HIGH" / "MEDIUM" / "LOW"
    # Cell imbalance features (mV) — populated when CELL_COLS present in segment
    cell_spread_start_mV: float = math.nan  # max-min cell voltage at window start
    cell_spread_end_mV:   float = math.nan  # max-min cell voltage at window end
    cell_spread_delta_mV: float = math.nan  # spread_end - spread_start (positive = diverging)
    weakest_cell_drop_mV: float = math.nan  # (min_cell_start - min_cell_end) mV


@dataclass
class SOHResult:
    # ── Full-cycle Coulomb-counting result ────────────────────────────────
    SOH_cc_pct:          Optional[float] = None
    Q_measured_mAh:      Optional[float] = None

    # ── ΔSOC method — primary short-window SOH estimator ─────────────────
    # Requires pre-discharge AND post-discharge idle (0 A) rows.
    # Formula: SOH = Q_discharged / (ΔSOC × C_rated) × 100
    SOH_delta_soc_pct:   Optional[float] = None   # SOH from ΔSOC method (%)
    V_ocv_end_cell:      Optional[float] = None   # post-discharge OCV per cell (V)
    soc_start_pct:       Optional[float] = None   # SOC at discharge start (%)
    soc_end_pct:         Optional[float] = None   # SOC at discharge end (%)
    delta_soc_pct:       Optional[float] = None   # SOC window traversed (%)

    # ── GPR fallback (no post-discharge rest available) ──────────────────
    # Gaussian Process Regressor on R_dc feature; replaces old MLR.
    # Provides calibrated uncertainty (window_std) alongside the estimate.
    SOH_window_pct:      Optional[float] = None
    window_std:          Optional[float] = None   # 1-sigma uncertainty (%)
    window_confidence:   str = "N/A"

    # ── Shared measurements ───────────────────────────────────────────────
    V_ocv_cell:          Optional[float] = None   # pre-discharge OCV per cell (V)
    R_dc_cell_mOhm:      Optional[float] = None   # DC internal resistance per cell (mΩ)
    surge_mV:            Optional[float] = None   # voltage sag at discharge onset (mV)
    I_stable_A:          Optional[float] = None   # stable discharge current (A)
    cell_temp_c:         Optional[float] = None   # median cell/ambient temp during discharge (°C)
    cell_voltages_start: list[float] = field(default_factory=list)
    max_imbalance_mV:    Optional[float] = None
    notes:               list[str] = field(default_factory=list)

    # ── ICA (Incremental Capacity Analysis) ──────────────────────────────
    # Populated only when a full discharge to cutoff is available.
    # None when skipped (partial log) or when cellpy is not installed.
    ica_result:          Optional[object] = None  # ICAResult from ica_engine.py


# ─── R_dc SOC normalisation ───────────────────────────────────────────────


def normalize_rdc_for_soc(
    R_dc_mOhm: float,
    soc_pct:   float,
    temp_c:    float = 25.0,
) -> float:
    """
    Correct a measured R_dc to its 50 % SOC equivalent.

    Background
    ----------
    P42A DC internal resistance is not purely a function of SOH — it also
    varies with SOC by ~5–10 % at 25 °C (larger at cold temperatures) due to
    lithium-ion diffusion kinetics that depend on electrode lithiation state.
    A fresh cell at 95 % SOC shows ~10 % higher R_dc than the same cell at
    50 % SOC; a cell at 2 % SOC also shows ~10 % higher R_dc.  Without
    correction, a 15-minute partial discharge log starting at 77 % SOC can
    produce a very different R_dc reading than one starting at 37 % SOC even
    for the same degradation state, making the GPR unreliable.

    Method
    ------
    Applies a multiplicative correction derived from phase-2 HCGT pulse tests
    (36 fresh P42A cells × 3 temperatures × 7 SOC levels, 1 404 measurements):

        factor(SOC, T)  = R_dc_fresh(50 % SOC, T) / R_dc_fresh(SOC, T)
        R_dc_norm       = R_dc_measured × factor(SOC_measured, T)

    The correction shape is assumed constant across ageing (SEI and
    lithium-plating resistance scale uniformly but retain the same
    SOC-kinetics profile — supported by electrochemical theory and consistent
    with the P42A phase-2 characterisation data).

    Temperature selection
    ---------------------
    Available tables: 5 °C, 25 °C, 40 °C.  The nearest table is used; no
    interpolation between temperature tables (acceptable error < 0.5 mΩ for
    |ΔT| ≤ 10 °C from a table boundary).

    Parameters
    ----------
    R_dc_mOhm : measured DC resistance per cell (mΩ)
    soc_pct   : state of charge at time of measurement (%)
    temp_c    : cell temperature at measurement (°C); default 25

    Returns
    -------
    float — R_dc normalised to 50 % SOC reference (mΩ).
    Returns R_dc_mOhm unchanged if it is NaN or ≤ 0.
    """
    if math.isnan(R_dc_mOhm) or R_dc_mOhm <= 0:
        return R_dc_mOhm

    # Clamp soc_pct gracefully (NaN → use 50 % → factor = 1.0, no correction)
    if math.isnan(soc_pct):
        soc_pct = 50.0

    # Select nearest temperature table
    available = sorted(P42A_RDC_SOC_NORM.keys())          # [5, 25, 40]
    nearest   = min(available, key=lambda t: abs(t - temp_c))
    table     = P42A_RDC_SOC_NORM[nearest]                # [(soc, factor), ...]

    soc_vals = [row[0] for row in table]
    fac_vals = [row[1] for row in table]

    # Clamp SOC to table range (avoids index errors; edge factors are used for
    # very low / very high SOC just outside the characterised range)
    soc_clamped = max(soc_vals[0], min(soc_vals[-1], soc_pct))

    # Piecewise-linear interpolation
    factor = fac_vals[-1]                                  # fallback: last entry
    for i in range(len(soc_vals) - 1):
        if soc_vals[i] <= soc_clamped <= soc_vals[i + 1]:
            frac   = (soc_clamped - soc_vals[i]) / (soc_vals[i + 1] - soc_vals[i])
            factor = fac_vals[i] + frac * (fac_vals[i + 1] - fac_vals[i])
            break

    return R_dc_mOhm * factor


# ─── OCV-SOC helpers ──────────────────────────────────────────────────────


def soc_from_ocv(ocv_v: float) -> float:
    """
    Map cell OCV (V) to SOC fraction [0..1] using P42A lookup table.
    Returns 1.0 if above table max, 0.0 if below table min.
    """
    table = P42A_OCV_SOC
    if ocv_v >= table[0][0]:
        return 1.0
    if ocv_v <= table[-1][0]:
        return 0.0
    for i in range(len(table) - 1):
        v_high, soc_high = table[i]
        v_low,  soc_low  = table[i + 1]
        if v_low <= ocv_v <= v_high:
            frac = (ocv_v - v_low) / (v_high - v_low)
            return soc_low + frac * (soc_high - soc_low)
    return math.nan


def ocv_slope_at(ocv_v: float) -> float:
    """
    Returns dOCV/dSOC (V per unit SOC fraction) at the given OCV.
    Used to normalise dV/dAh across different starting SOC levels.
    Higher slope = curve is steeper at that SOC (e.g. mid SOC > full SOC).
    """
    table = P42A_OCV_SOC
    for i in range(len(table) - 1):
        v_high, soc_high = table[i]
        v_low,  soc_low  = table[i + 1]
        if v_low <= ocv_v <= v_high:
            return (v_high - v_low) / (soc_high - soc_low)
    return 0.45  # fallback: typical NMC plateau slope


# ─── OCV measurement ──────────────────────────────────────────────────────


def measure_ocv(df: pd.DataFrame) -> float:
    """
    OCV = mean cell voltage from idle rows STRICTLY BEFORE the first
    discharge sample. Never use post-discharge idle rows.

    Returns V/cell. Returns NaN if no pre-discharge idle found.
    """
    dis_mask = df["Current"] < -500
    if not dis_mask.any():
        return math.nan

    first_idx = dis_mask.idxmax()
    pre = df.loc[:first_idx - 1]
    idle = pre[pre["Current"].abs() < 50]

    if len(idle) == 0:
        # Fallback: use the very first row if it looks like OCV
        first_v = df[CELL_COLS].iloc[0].mean() / 1000.0
        return first_v if first_v > 3.0 else math.nan

    return idle[CELL_COLS].mean(axis=1).mean() / 1000.0


def measure_end_ocv(df: pd.DataFrame) -> float:
    """
    Post-discharge OCV per cell (V), measured from idle rows AFTER the last
    discharge sample.

    Fitting strategy
    ----------------
    Battery voltage relaxes exponentially after load removal:
        V(t) = V_inf + A · exp(-(t - t0) / τ)

    where V_inf is the true equilibrium OCV.  With ≥ 5 idle samples we fit
    this curve with scipy.optimize.curve_fit and return V_inf directly.
    With 2–4 samples we return the last idle value (voltage is still rising
    but the correction is small for typical 30–120 s rest periods).
    With 1 sample we return that single value.

    Returns V/cell in V.  Returns NaN if no post-discharge idle rows exist.
    """
    dis_mask = df["Current"] < -500
    if not dis_mask.any():
        return math.nan

    last_dis_idx = df.index[dis_mask][-1]
    post         = df.loc[last_dis_idx + 1:]
    idle         = post[post["Current"].abs() < 50]

    if len(idle) == 0:
        return math.nan

    # Mean of all cell voltage columns → V/cell
    V_idle = idle[CELL_COLS].mean(axis=1).values / 1000.0

    if len(idle) == 1:
        return float(V_idle[0])

    if len(idle) < 5:
        # Not enough points for a reliable exponential fit.
        # If voltage is still monotonically rising, do a linear extrapolation
        # toward the asymptote rather than just returning the last value —
        # returning the last value significantly underestimates OCV when rest
        # is short (observed errors of 80–200 mV, causing ΔSOC SOH errors of
        # 10–25 % in real tests).
        V_first = float(V_idle[0])
        V_last  = float(V_idle[-1])
        t_idle_short = idle["ElapsedTime"].values.astype(float)
        dt_rest = t_idle_short[-1] - t_idle_short[0]

        if dt_rest > 0 and V_last > V_first:
            # Voltage is still rising — extrapolate with decaying rate
            # Assume relaxation time constant τ ≈ 60 s (typical NMC after discharge)
            # V(t) ≈ V_inf + (V_start - V_inf) * exp(-t/τ)
            # With only a few points, use the measured dV/dt to estimate V_inf
            dv_per_s = (V_last - V_first) / max(dt_rest, 1.0)
            tau_est  = 60.0
            # V_inf ≈ V_last + dV/dt * τ_remaining (simple first-order approximation)
            V_inf_est = V_last + dv_per_s * tau_est * 0.5
            # Cap: no more than 300 mV above last value (physical limit for NMC)
            V_inf_est = min(V_inf_est, V_last + 0.300)
            # Must stay in valid cell voltage range
            V_inf_est = max(2.5, min(4.2, V_inf_est))
            return V_inf_est

        return V_last

    # ── Exponential relaxation fit ────────────────────────────────────────
    t_idle = idle["ElapsedTime"].values.astype(float)
    t0     = t_idle[0]

    def _relax(t: np.ndarray, V_inf: float, A: float, tau: float) -> np.ndarray:
        return V_inf + A * np.exp(-(t - t0) / np.maximum(tau, 1.0))

    try:
        from scipy.optimize import curve_fit

        V_first = float(V_idle[0])
        V_last  = float(V_idle[-1])
        p0      = [V_last + 0.05, V_first - V_last - 0.05, 60.0]

        popt, _ = curve_fit(
            _relax, t_idle, V_idle,
            p0     = p0,
            bounds = ([2.0, -2.0, 1.0], [4.5, 0.5, 3600.0]),
            maxfev = 5000,
        )
        V_inf_fit = float(popt[0])

        # Sanity: extrapolated OCV must be above the last measured value.
        # Cap raised from 150 mV → 350 mV to accommodate short rest periods.
        # Rationale: after a partial discharge ending at 30–50 % SOC, a 30–60 s
        # rest leaves 150–280 mV of relaxation still pending (measured in lab).
        # The old 150 mV cap caused the fit to be rejected and fell back to the
        # raw V_last, producing ΔSOC SOH errors of 15–25 % in real tests.
        if V_last <= V_inf_fit <= V_last + 0.350:
            return V_inf_fit
        elif V_inf_fit > V_last + 0.350:
            # Fit converged but predicts an unrealistically large jump —
            # trust the cap, return the capped value rather than falling back
            # to the raw V_last (which is always the worst option).
            return V_last + 0.300
        else:
            # Fit diverged downward — fall back to last idle value
            return V_last

    except Exception:
        return float(V_idle[-1])


# ─── Pre/post-discharge rest duration helpers ──────────────────────────────


def get_pre_rest_duration(df: pd.DataFrame) -> float:
    """
    Return the duration in seconds of idle (0 A) rows that precede the first
    discharge sample. Returns 0.0 if no pre-discharge idle rows are found.

    Used for log quality pre-flight check: OCV settles in ~5 min at 0 A.
    A short pre-rest (<300 s) means OCV may be elevated by prior current,
    causing SOC_start to be overestimated and ΔSOC SOH to be underestimated.
    """
    dis_mask = df["Current"] < -500
    if not dis_mask.any():
        return 0.0
    first_dis_idx = df.index[dis_mask][0]
    pre = df.loc[:first_dis_idx - 1]
    idle = pre[pre["Current"].abs() < 50]
    if len(idle) < 2:
        return 0.0
    t = idle["ElapsedTime"].values.astype(float)
    return float(t[-1] - t[0])


def get_post_rest_duration(df: pd.DataFrame) -> float:
    """
    Return the duration in seconds of idle (0 A) rows that follow the last
    discharge sample.

    Used to assess whether the post-discharge rest is long enough for the OCV
    to settle in the NMC plateau region.  Returns 0.0 if no post-discharge
    idle rows are found.
    """
    dis_mask = df["Current"] < -500
    if not dis_mask.any():
        return 0.0
    last_dis_idx = df.index[dis_mask][-1]
    post = df.loc[last_dis_idx + 1:]
    idle = post[post["Current"].abs() < 50]
    if len(idle) < 2:
        return 0.0
    t = idle["ElapsedTime"].values.astype(float)
    return float(t[-1] - t[0])


# ─── Discharge segment extraction ─────────────────────────────────────────


def get_discharge_segment(df: pd.DataFrame) -> pd.DataFrame:
    """
    Find the longest continuous block of discharge samples (Current < -500 mA).
    Adds columns: cum_mAh, Vcell_avg, Vcell_min.
    Returns a reset-index DataFrame.
    """
    df = df.copy()
    df["Vcell_avg"] = df[CELL_COLS].mean(axis=1) / 1000.0    # V
    df["Vcell_min"] = df[CELL_COLS].min(axis=1)               # mV (for cutoff)

    df["_is_dis"] = df["Current"] < -500
    df["_blk"]    = (df["_is_dis"] != df["_is_dis"].shift()).cumsum()
    blocks = df[df["_is_dis"]].groupby("_blk").size()

    if blocks.empty:
        raise ValueError("No discharge data found in segment")

    seg = (
        df[(df["_blk"] == blocks.idxmax()) & df["_is_dis"]]
        .copy()
        .reset_index(drop=True)
    )
    seg.drop(columns=["_is_dis", "_blk"], inplace=True)

    dt               = seg["ElapsedTime"].diff().fillna(0).values
    I_mA             = -seg["Current"].values          # positive mA
    seg["cum_mAh"]   = np.cumsum(I_mA * dt / 3600.0)  # mAh

    return seg


# ─── Surge voltage + R_DC ─────────────────────────────────────────────────


def measure_surge(seg: pd.DataFrame, V_ocv_cell: float) -> SurgeResult:
    """
    Extract DC internal resistance from the current onset.
    Skips SURGE_SKIP transient samples, averages the next SURGE_AVG samples.
    """
    end = SURGE_SKIP + SURGE_AVG
    stable = seg.iloc[SURGE_SKIP : end]

    I_stable_A    = -stable["Current"].mean() / 1000.0   # A (positive)
    V_loaded_cell  = stable["Vcell_avg"].mean()            # V

    if I_stable_A <= 0:
        return SurgeResult(
            R_dc_cell_mOhm=math.nan,
            dV_surge_mV=math.nan,
            I_stable_A=I_stable_A,
            V_loaded_cell=V_loaded_cell,
            V_ocv_cell=V_ocv_cell,
        )

    dV_surge_mV    = (V_ocv_cell - V_loaded_cell) * 1000.0
    I_cell_A       = I_stable_A / N_PARALLEL          # per-cell current (3p pack)
    R_dc_cell_mOhm = dV_surge_mV / I_cell_A

    return SurgeResult(
        R_dc_cell_mOhm=R_dc_cell_mOhm,
        dV_surge_mV=dV_surge_mV,
        I_stable_A=I_stable_A,
        V_loaded_cell=V_loaded_cell,
        V_ocv_cell=V_ocv_cell,
    )


def measure_surge_variable_current(
    seg: pd.DataFrame, V_ocv_cell: float, step_threshold_A: float = 0.5
) -> SurgeResult:
    """
    For variable / pulsed current profiles.
    Detects current steps, extracts R_DC at each step, returns median result.
    Falls back to simple surge if fewer than 2 steps detected.
    """
    I_A = -seg["Current"].values / 1000.0   # positive A array
    dI  = np.diff(I_A)

    step_indices = np.where(np.abs(dI) > step_threshold_A)[0]
    if len(step_indices) < 2:
        return measure_surge(seg, V_ocv_cell)

    r_vals = []
    for idx in step_indices[:8]:   # use up to 8 steps
        i1 = max(0, idx - 1)
        i2 = min(len(seg) - 1, idx + 3)
        if i2 <= i1:
            continue
        v_before = seg["Vcell_avg"].iloc[i1]
        v_after  = seg["Vcell_avg"].iloc[i2]
        i_before = I_A[i1]
        i_after  = I_A[i2]
        dI_step       = i_after - i_before            # pack current step (A)
        dI_cell_step  = dI_step / N_PARALLEL          # per-cell current step
        dV_step       = (v_before - v_after) * 1000.0 # per-cell voltage step (mV)
        if abs(dI_cell_step) > 0.1:
            r_vals.append(dV_step / dI_cell_step)

    if not r_vals:
        return measure_surge(seg, V_ocv_cell)

    R_dc_cell_mOhm = float(np.median(r_vals))
    stable_I = float(np.median(-seg["Current"].values[3:8] / 1000.0))
    V_loaded = float(seg["Vcell_avg"].iloc[SURGE_SKIP + 1])
    dV_surge = (V_ocv_cell - V_loaded) * 1000.0

    return SurgeResult(
        R_dc_cell_mOhm=R_dc_cell_mOhm,
        dV_surge_mV=dV_surge,
        I_stable_A=stable_I,
        V_loaded_cell=V_loaded,
        V_ocv_cell=V_ocv_cell,
    )


# ─── IR-compensated OCV ───────────────────────────────────────────────────


def ir_correct(seg: pd.DataFrame, R_dc_cell_mOhm: float) -> np.ndarray:
    """
    V_OCV_est(t) = V_cell_avg(t) + I_pack(t)/N_PARALLEL * R_dc_cell/1000
    Returns array of estimated OCV per cell in V.
    """
    I_pack_A = -seg["Current"].values / 1000.0
    I_cell_A = I_pack_A / N_PARALLEL
    V_drop   = I_cell_A * R_dc_cell_mOhm / 1000.0
    return seg["Vcell_avg"].values + V_drop


# ─── Full-cycle Coulomb counting ──────────────────────────────────────────


def soh_fullcycle(
    seg: pd.DataFrame,
    soc_start: Optional[float] = None,
) -> tuple[float, float]:
    """
    SOH from Coulomb counting, clipped at 2.5 V/cell cutoff.
    Returns (SOH_pct, Q_mAh).

    Formula
    -------
    If soc_start is provided (fraction 0..1), the discharge is a partial-charge
    test. The correct SOH formula normalises by the SOC window, not the full
    nominal capacity:

        SOH = Q_measured / (soc_start × C_rated) × 100

    This is mathematically identical to ΔSOC when soc_end ≈ 0, and is valid
    any time the battery is discharged to its cutoff voltage regardless of
    starting SOC.

    Without soc_start (None), the old formula Q / C_rated is used.  This is
    only correct for full-charge starts (soc_start ≈ 100 %) and will
    underestimate SOH when the battery starts below full charge.
    """
    cutoff_mV = CUTOFF_V_CELL * 1000
    valid     = seg[seg["Vcell_min"] >= cutoff_mV]

    if len(valid) == 0:
        valid = seg  # entire segment is below cutoff — use all but flag it

    Q_mAh = float(valid["cum_mAh"].iloc[-1])

    if soc_start is not None and soc_start > 0.05:
        # Partial-charge-aware SOH: normalise by actual SOC window discharged
        soh_pct = (Q_mAh / (soc_start * DESIGN_CAP_mAh)) * 100.0
    else:
        # Legacy formula: valid only for near-full-charge starts
        soh_pct = Q_mAh / DESIGN_CAP_mAh * 100.0

    return soh_pct, Q_mAh


# ─── ΔSOC SOH estimator (primary short-window method) ─────────────────────


def soh_from_delta_soc(
    Q_mAh:     float,
    soc_start: float,
    soc_end:   float,
) -> float:
    """
    Physics-direct SOH from the ΔSOC method.

    Principle
    ---------
    The pack delivered Q_mAh while traversing a SOC window of
    (soc_start − soc_end).  A new pack at the same SOC window would deliver
    DESIGN_CAP_mAh × ΔSOC.  The ratio IS the capacity-based SOH:

        SOH [%] = Q_measured / (ΔSOC × C_rated) × 100

    This works at ANY starting SOC and with ANY constant or variable current
    — the only inputs required are:
        • Q (Coulomb counting of the discharge segment)
        • OCV_start (from pre-discharge idle rows)
        • OCV_end   (from post-discharge idle rows, or exponential extrapolation)

    Parameters
    ----------
    Q_mAh     : charge extracted during discharge (pack mAh)
    soc_start : SOC fraction at discharge start  [0..1]  (from OCV table lookup)
    soc_end   : SOC fraction at discharge end    [0..1]  (from OCV table lookup)

    Returns SOH in %.  Returns NaN if ΔSOC < 2 % (window too narrow to be
    reliable given OCV table interpolation uncertainty of ~0.5–1 %).
    Clamped to [50, 110] — values above 100 are possible for cells with
    capacity above nominal and are physically real.
    """
    delta_soc = soc_start - soc_end
    if delta_soc < 0.02:
        return math.nan                              # window too narrow

    soh = (Q_mAh / (delta_soc * DESIGN_CAP_mAh)) * 100.0
    return max(50.0, min(110.0, soh))


# ─── Short-window features ────────────────────────────────────────────────


def extract_window_features(
    seg:              pd.DataFrame,
    R_dc_cell_mOhm:   float,
    V_ocv_cell:       float,
    window_s:         float = 900.0,
) -> WindowFeatures:
    """
    Extract SOH-discriminating features from a partial discharge window.
    x-axis is cumulative Ah so variable current is handled correctly.
    """
    t0  = seg["ElapsedTime"].iloc[0]
    win = seg[seg["ElapsedTime"] <= t0 + window_s].copy()

    if len(win) < 5:
        raise ValueError(f"Window too short: only {len(win)} samples in {window_s}s")

    V_ocv_win = ir_correct(win, R_dc_cell_mOhm)
    q_win     = win["cum_mAh"].values

    # First stable OCV (skip transient)
    stable_start = min(SURGE_SKIP + 1, len(V_ocv_win) - 2)
    V_start = float(V_ocv_win[stable_start])
    V_end   = float(V_ocv_win[-1])
    Q_total = float(q_win[-1])

    dV_mV = (V_start - V_end) * 1000.0
    dVdAh = dV_mV / Q_total if Q_total > 0 else math.nan

    # OCV at fixed Ah landmarks
    V_at_300 = math.nan
    V_at_500 = math.nan
    for i, q in enumerate(q_win):
        if math.isnan(V_at_300) and q >= 300:
            V_at_300 = float(V_ocv_win[i])
        if math.isnan(V_at_500) and q >= 500:
            V_at_500 = float(V_ocv_win[i])

    # ── SOC-normalised features ────────────────────────────────────────────
    # dV_dAh_norm: divide raw dV/dAh by the OCV curve steepness at V_ocv_start.
    # This removes the bias introduced by different starting SOC levels —
    # a steeper NMC curve naturally produces higher dV/dAh even for healthy cells.
    slope        = ocv_slope_at(V_ocv_cell)
    dVdAh_norm   = dVdAh / slope if (slope > 0 and not math.isnan(dVdAh)) else math.nan

    # delta_V_500: drop from starting OCV to the OCV at 500 pack-mAh.
    # Relative to starting voltage, so it is SOC-independent.
    # A degraded cell loses voltage faster -> larger delta.
    delta_V_500  = (V_ocv_cell - V_at_500) * 1000.0 if not math.isnan(V_at_500) else math.nan

    # SOC at test start
    soc_start = soc_from_ocv(V_ocv_cell) * 100.0

    # Confidence based on how far into the NMC curve the window goes
    if V_end < 3.85:
        confidence = "HIGH"
    elif V_end < 3.95:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    # ── Cell imbalance features ────────────────────────────────────────────
    cell_spread_start = math.nan
    cell_spread_end   = math.nan
    cell_spread_delta = math.nan
    weakest_drop      = math.nan

    cell_cols_present = [c for c in CELL_COLS if c in win.columns]
    if len(cell_cols_present) == 6:
        # Use the stable start index (same as voltage baseline above)
        cells_start = win[cell_cols_present].iloc[stable_start].values.astype(float)
        cells_end   = win[cell_cols_present].iloc[-1].values.astype(float)

        spread_start_mv = float(np.max(cells_start) - np.min(cells_start))
        spread_end_mv   = float(np.max(cells_end)   - np.min(cells_end))

        cell_spread_start = spread_start_mv
        cell_spread_end   = spread_end_mv
        cell_spread_delta = spread_end_mv - spread_start_mv
        weakest_drop      = float(np.min(cells_start) - np.min(cells_end))  # mV drop of weakest cell

    return WindowFeatures(
        V_ocv_start=V_ocv_cell,
        R_dc_cell_mOhm=R_dc_cell_mOhm,
        dV_mV=dV_mV,
        dV_dAh=dVdAh,
        Q_win_mAh=Q_total,
        V_at_300mAh=V_at_300,
        V_at_500mAh=V_at_500,
        dV_dAh_norm=dVdAh_norm,
        delta_V_500_mV=delta_V_500,
        soc_start_pct=soc_start,
        confidence=confidence,
        cell_spread_start_mV=cell_spread_start,
        cell_spread_end_mV=cell_spread_end,
        cell_spread_delta_mV=cell_spread_delta,
        weakest_cell_drop_mV=weakest_drop,
    )


# ─── Short-window SOH from features ───────────────────────────────────────


def soh_from_gpr(
    R_dc_mOhm: float,
    soc_pct:   float = 50.0,
    temp_c:    float = 25.0,
) -> tuple[float, float]:
    """
    SOH estimation via Gaussian Process Regression on SOC-normalised R_dc.

    Workflow
    --------
    1. Normalise R_dc_mOhm to its 50 % SOC equivalent using the HCGT-derived
       P42A_RDC_SOC_NORM table (see normalize_rdc_for_soc for details).
    2. Feed R_dc_norm as the single GPR feature — the training data was also
       normalised to 50 % SOC, so model and inference share the same feature
       space regardless of the SOC at which the log was captured.

    This fixes the original problem: a partial discharge log starting at any
    SOC (37 %, 50 %, 77 %…) now yields the same SOH estimate for the same
    degradation state, because both the training features and the inference
    feature are expressed in the same 50 %-SOC-reference frame.

    Kernel: Matern(ν=1.5) + WhiteKernel, fitted on 8 real P42A 6s3p tests.
    Returns (SOH_mean_pct, SOH_std_pct) — SOH_mean clamped to [50, 110],
    SOH_std is 1-sigma predictive uncertainty in %.

    Falls back to legacy MLR (std=math.nan) if scikit-learn is unavailable.

    Parameters
    ----------
    R_dc_mOhm : measured DC resistance per cell (mΩ)
    soc_pct   : SOC at the time of measurement (%) — used for normalisation
    temp_c    : cell temperature at measurement (°C) — selects norm table
    """
    global _gpr_model

    # ── Normalise R_dc to 50 % SOC reference ─────────────────────────────
    R_dc_norm = normalize_rdc_for_soc(R_dc_mOhm, soc_pct, temp_c)

    if not _SKLEARN_AVAILABLE:
        # Legacy MLR fallback — use normalised R_dc so it at least benefits
        # from the SOC correction even without the GPR uncertainty estimate.
        B   = SOH_REGRESSION_COEFFS
        soh = B["B0"] + B["B1"] * R_dc_norm + B["B2"] * 90.0 + B["B3"] * R_dc_norm * 90.0
        return max(50.0, min(110.0, soh)), math.nan

    if _gpr_model is None:
        _gpr_model = _build_gpr()

    X         = np.array([[R_dc_norm]])
    mean, std = _gpr_model.predict(X, return_std=True)
    soh_mean  = float(max(50.0, min(110.0, mean[0])))
    soh_std   = float(std[0])
    return soh_mean, soh_std


# ─── IDW Estimator (sliding-window training data) ──────────────────────────


_idw_estimator = None   # built lazily on first call


class IDWEstimator:
    """
    Inverse Distance Weighting SOH estimator.

    Trained on sliding windows extracted from full discharge logs at multiple
    SOC starting levels (see calibrate3.py and config.IDW_TRAINING_WINDOWS).

    Features
    --------
    dV_dAh_norm          : voltage drop per mAh, normalised by OCV slope
                           — primary SOH indicator, mostly SOC-independent
    soc_start_pct        : starting SOC — ensures like-for-like comparison
    cell_spread_start_mV : cell imbalance at window start
    cell_spread_delta_mV : spread growth over window (identifies diverging packs)

    IDW is preferred over GPR for this dataset because:
    - Only 8 training batteries → GPR over-extrapolates
    - Sliding windows give ~50 training samples from the same 8 batteries
    - Cell imbalance features catch packs where IR alone is misleading
    """

    def __init__(self, training_data: list, weights: dict) -> None:
        self._data    = training_data
        self._weights = weights

        # Per-feature normalisation (std over training set)
        feats = ["dV_dAh_norm", "soc_start_pct", "cell_spread_start_mV", "cell_spread_delta_mV"]
        self._std: dict = {}
        for f in feats:
            vals = [d[f] for d in training_data if not math.isnan(float(d.get(f, math.nan)))]
            std  = float(np.std(vals)) if len(vals) > 1 else 1.0
            self._std[f] = std if std > 0 else 1.0

    def predict(
        self,
        dV_dAh_norm:          float,
        soc_start_pct:        float,
        cell_spread_start_mV: float = math.nan,
        cell_spread_delta_mV: float = math.nan,
    ) -> tuple:
        """Return (SOH_mean_pct, SOH_std_pct)."""
        test = {
            "dV_dAh_norm":          dV_dAh_norm,
            "soc_start_pct":        soc_start_pct,
            "cell_spread_start_mV": cell_spread_start_mV,
            "cell_spread_delta_mV": cell_spread_delta_mV,
        }

        dists = []
        sohs  = []
        for d in self._data:
            dist_sq = 0.0
            for feat, w in self._weights.items():
                v_t = float(test.get(feat, math.nan))
                v_r = float(d.get(feat, math.nan))
                if math.isnan(v_t) or math.isnan(v_r):
                    continue
                dist_sq += w * ((v_t - v_r) / self._std[feat]) ** 2
            dists.append(math.sqrt(dist_sq))
            sohs.append(float(d["known_soh"]))

        if not dists:
            return math.nan, math.nan

        dists_arr = np.array(dists)
        sohs_arr  = np.array(sohs)
        eps       = 1e-6

        inv_d    = 1.0 / (dists_arr + eps)
        soh_mean = float(np.sum(inv_d * sohs_arr) / np.sum(inv_d))
        soh_mean = max(50.0, min(110.0, soh_mean))

        # Uncertainty: weighted spread among k nearest neighbours + distance component
        k        = min(5, len(dists_arr))
        top_idx  = np.argsort(dists_arr)[:k]
        top_sohs = sohs_arr[top_idx]
        top_inv  = 1.0 / (dists_arr[top_idx] + eps)
        w_spread = float(np.sqrt(
            np.sum(top_inv * (top_sohs - soh_mean) ** 2) / np.sum(top_inv)
        ))
        dist_unc = float(dists_arr.min()) * 1.0   # 1 % per normalised unit distance
        soh_std  = math.sqrt(w_spread ** 2 + dist_unc ** 2)

        return soh_mean, soh_std


def _build_idw() -> IDWEstimator:
    from config import IDW_TRAINING_WINDOWS, IDW_FEATURE_WEIGHTS
    return IDWEstimator(IDW_TRAINING_WINDOWS, IDW_FEATURE_WEIGHTS)


def soh_from_idw(
    dV_dAh_norm:          float,
    soc_start_pct:        float,
    cell_spread_start_mV: float = math.nan,
    cell_spread_delta_mV: float = math.nan,
) -> tuple:
    """
    SOH estimation via Inverse Distance Weighting on sliding-window features.

    Returns (SOH_mean_pct, SOH_std_pct).  Falls back to GPR when
    IDW_TRAINING_WINDOWS is empty (config not yet calibrated).
    """
    global _idw_estimator
    from config import IDW_TRAINING_WINDOWS
    if not IDW_TRAINING_WINDOWS:
        # Training data not yet generated — fall back to GPR
        return math.nan, math.nan

    if _idw_estimator is None:
        _idw_estimator = _build_idw()

    return _idw_estimator.predict(
        dV_dAh_norm=dV_dAh_norm,
        soc_start_pct=soc_start_pct,
        cell_spread_start_mV=cell_spread_start_mV,
        cell_spread_delta_mV=cell_spread_delta_mV,
    )


def soh_from_mlr(R_dc: float, soc_pct: float) -> float:
    """
    MLR approach 2 fallback: SOH = B0 + B1*R_dc + B2*SOC + B3*(R_dc*SOC).

    LOOCV RMSE = 4.2 % across 8 batteries (better than IDW 6.96 % and GPR).
    Used when IDW_TRAINING_WINDOWS is not populated or IDW returns NaN.

    Returns SOH_pct, or math.nan if inputs are invalid.
    """
    if math.isnan(R_dc) or math.isnan(soc_pct):
        return math.nan
    c = SOH_REGRESSION_COEFFS
    soh = c["B0"] + c["B1"] * R_dc + c["B2"] * soc_pct + c["B3"] * (R_dc * soc_pct)
    return float(max(50.0, min(110.0, soh)))


# ─── Sliding-window training data builder ─────────────────────────────────


def build_sliding_windows(
    df:         pd.DataFrame,
    known_soh:  float,
    target_socs: "list[float] | None" = None,
    window_s:   float = 900.0,
) -> "list[dict]":
    """
    Extract multiple 15-min windows from a full discharge log at different
    SOC starting levels.  Each window is labelled with known_soh.

    Returns a list of feature dicts compatible with IDW_TRAINING_WINDOWS.

    Parameters
    ----------
    df          : normalised DataFrame from csv_parser.load()
    known_soh   : Coulomb-counted SOH for this discharge log (%)
    target_socs : list of SOC % levels at which to start windows
                  Default: [90, 80, 70, 60, 50, 40, 30]
    window_s    : window duration in seconds (default 900 = 15 min)
    """
    if target_socs is None:
        target_socs = [90.0, 80.0, 70.0, 60.0, 50.0, 40.0, 30.0]

    V_ocv = measure_ocv(df)
    if math.isnan(V_ocv):
        return []

    try:
        seg = get_discharge_segment(df)
    except ValueError:
        return []

    # Measure R_dc at discharge start (used for IR correction throughout)
    I_arr  = -seg["Current"].values / 1000.0
    I_std  = float(np.std(I_arr))
    I_mean = float(np.mean(I_arr))
    cv     = I_std / (I_mean + 1e-3)
    if cv > 0.15:
        I_trend = float(np.polyfit(np.arange(len(I_arr)), I_arr, 1)[0])
        if I_trend < -0.005 and cv < 0.40:
            surge = measure_surge(seg, V_ocv)
        else:
            surge = measure_surge_variable_current(seg, V_ocv)
    else:
        surge = measure_surge(seg, V_ocv)

    R_dc = surge.R_dc_cell_mOhm
    if math.isnan(R_dc) or R_dc <= 0:
        return []

    # Track SOC through the discharge via IR-corrected OCV
    V_ocv_arr = ir_correct(seg, R_dc)          # V/cell estimated OCV
    soc_arr   = np.array([soc_from_ocv(v) * 100.0 for v in V_ocv_arr])

    t_arr  = seg["ElapsedTime"].values.astype(float)
    t_last = float(t_arr[-1])

    windows = []
    for target_soc in target_socs:
        # Find first index where SOC drops to target
        below = np.where(soc_arr <= target_soc)[0]
        if len(below) == 0:
            continue
        start_idx = int(below[0])

        t_win_start = float(t_arr[start_idx])

        # Need at least 75 % of window_s remaining after this point
        if t_last - t_win_start < window_s * 0.75:
            continue

        # Build sub-segment starting from start_idx
        win_seg = seg.iloc[start_idx:].copy().reset_index(drop=True)

        # Re-zero elapsed time and cumulative charge for the sub-window
        t0 = float(win_seg["ElapsedTime"].iloc[0])
        q0 = float(win_seg["cum_mAh"].iloc[0])
        win_seg["ElapsedTime"] = win_seg["ElapsedTime"].values - t0
        win_seg["cum_mAh"]     = win_seg["cum_mAh"].values     - q0

        # OCV at window start = IR-corrected value at start_idx
        V_ocv_win = float(V_ocv_arr[start_idx])

        try:
            feats = extract_window_features(win_seg, R_dc, V_ocv_win, window_s)
        except Exception:
            continue

        if math.isnan(feats.dV_dAh_norm):
            continue

        windows.append({
            "known_soh":            known_soh,
            "soc_start_pct":        float(soc_arr[start_idx]),
            "dV_dAh_norm":          feats.dV_dAh_norm,
            "cell_spread_start_mV": feats.cell_spread_start_mV,
            "cell_spread_delta_mV": feats.cell_spread_delta_mV,
            "weakest_cell_drop_mV": feats.weakest_cell_drop_mV,
            "R_dc_cell_mOhm":       R_dc,
        })

    return windows


# ─── High-level entry point ───────────────────────────────────────────────


def analyse(df: pd.DataFrame, window_s: float = 900.0) -> SOHResult:
    """
    Run full SOH analysis on a loaded DataFrame.

    Parameters
    ----------
    df       : normalised DataFrame from csv_parser.load()
    window_s : short-window duration in seconds (default 900 = 15 min)

    Returns
    -------
    SOHResult dataclass with all estimates and measurements.
    """
    result = SOHResult()
    notes  = result.notes

    # ── Pre-discharge rest quality check ─────────────────────────────────
    # OCV settles exponentially after current stops; ~5 min is needed for
    # the cell voltage to reach within 1–2 mV of true equilibrium.
    # A short pre-rest causes SOC_start to be overestimated (voltage still
    # elevated from charging), which slightly biases the ΔSOC SOH result.
    MIN_PRE_REST_S = 300.0   # 5 minutes recommended
    pre_rest_s = get_pre_rest_duration(df)
    if 0 < pre_rest_s < MIN_PRE_REST_S:
        notes.append(
            f"WARN: Pre-discharge rest only {pre_rest_s:.0f} s "
            f"(recommended >= {MIN_PRE_REST_S:.0f} s / 5 min). "
            "Short pre-rest: OCV may not have reached equilibrium — "
            "SOC_start may be slightly overestimated."
        )

    # ── OCV ──────────────────────────────────────────────────────────────
    V_ocv = measure_ocv(df)
    result.V_ocv_cell = V_ocv

    if math.isnan(V_ocv):
        notes.append("WARN: No pre-discharge idle period found --OCV unavailable")
    elif V_ocv > 4.05:
        notes.append(
            f"WARN: Starting OCV is {V_ocv:.3f} V/cell (SOC > 95 %). "
            "A 15-min discharge from full charge stays entirely in the flat NMC "
            "plateau (3.85–4.20 V/cell, ~6 mV/% SOC). A ±5 mV OCV error translates "
            "to ±0.8 % SOC error; for a 10 % ΔSOC window this means ±8 % SOH error. "
            "ΔSOC accuracy requires > 10 min post-discharge rest at 0 A in the plateau. "
            "For reliable results: pre-discharge to 80–85 % SOC before the 15-min test, "
            "or run a full discharge to cutoff."
        )

    # ── Cell voltages at start ────────────────────────────────────────────
    dis_mask  = df["Current"] < -500
    first_idx = dis_mask.idxmax() if dis_mask.any() else 0
    pre_row   = df.loc[: max(0, first_idx - 1)].iloc[-1]
    result.cell_voltages_start = [
        round(float(pre_row[c]) / 1000.0, 4) for c in CELL_COLS if c in pre_row
    ]
    if result.cell_voltages_start:
        imb = max(result.cell_voltages_start) - min(result.cell_voltages_start)
        result.max_imbalance_mV = round(imb * 1000.0, 1)
        if imb > 0.050:
            notes.append(f"WARN: High cell imbalance: {imb * 1000:.0f} mV --check BMS balancing")

    # ── Discharge segment ─────────────────────────────────────────────────
    try:
        seg = get_discharge_segment(df)
    except ValueError as e:
        notes.append(f"ERROR: {e}")
        return result

    # ── Surge + R_DC ──────────────────────────────────────────────────────
    if not math.isnan(V_ocv):
        # Classify current profile
        I_arr  = -seg["Current"].values / 1000.0
        I_std  = float(np.std(I_arr))
        I_mean = float(np.mean(I_arr))
        cv     = I_std / (I_mean + 1e-3)

        if cv > 0.15:
            # Check for resistive load bank: current decreases monotonically
            # as battery voltage drops (I = V_pack / R_load).
            # Linear trend fit: negative slope + moderate CV = resistive profile.
            I_trend = float(np.polyfit(np.arange(len(I_arr)), I_arr, 1)[0])
            if I_trend < -0.005 and cv < 0.40:
                # Resistive load --simple surge is correct (first samples ~ steady)
                surge = measure_surge(seg, V_ocv)
                notes.append(
                    "INFO: Resistive load profile detected --current decreases as "
                    "battery discharges. R_DC extracted from discharge onset."
                )
            else:
                # Pulsed / stepped current profile
                surge = measure_surge_variable_current(seg, V_ocv)
                notes.append("INFO: Variable current detected --R_DC from step analysis")
        else:
            surge = measure_surge(seg, V_ocv)

        result.R_dc_cell_mOhm = round(surge.R_dc_cell_mOhm, 1)
        result.surge_mV        = round(surge.dV_surge_mV, 1)
        result.I_stable_A      = round(surge.I_stable_A, 2)

        if result.R_dc_cell_mOhm > 50:
            notes.append(f"WARN: High R_DC ({result.R_dc_cell_mOhm} mOhm/cell) --significant degradation or connection issue")
    else:
        surge = None

    # ── Full-cycle Coulomb counting ───────────────────────────────────────
    # Compute soc_start from pre-discharge OCV for the SOC-aware CC formula.
    soc_start_for_cc = soc_from_ocv(V_ocv) if not math.isnan(V_ocv) else None
    soh_cc, Q_mAh = soh_fullcycle(seg, soc_start=soc_start_for_cc)

    V_end_min = seg["Vcell_min"].iloc[-1] / 1000.0

    # Only report CC SOH if discharge reached near-cutoff (< 3.0 V/cell).
    # If the file ends with cells still above 3.0 V it is a partial-discharge
    # snippet — CC would report a fraction of pack capacity, not SOH.
    CC_VALID_THRESHOLD_V = 3.0
    if V_end_min >= CC_VALID_THRESHOLD_V:
        result.SOH_cc_pct     = None
        result.Q_measured_mAh = round(Q_mAh, 0)
        notes.append(
            f"INFO: Discharge is incomplete (end voltage {V_end_min:.3f} V/cell — "
            f"above {CC_VALID_THRESHOLD_V} V cutoff threshold). "
            "Full-cycle SOH not available — ΔSOC or regression estimate will be used."
        )
    else:
        result.SOH_cc_pct     = round(soh_cc, 1)
        result.Q_measured_mAh = round(Q_mAh, 0)
        if V_end_min < CUTOFF_V_CELL:
            notes.append(
                f"WARN: Discharge went below {CUTOFF_V_CELL} V cutoff "
                f"(min {V_end_min:.3f} V) — CC clipped at 2.5 V"
            )
        if soc_start_for_cc is not None and soc_start_for_cc < 0.95:
            notes.append(
                f"INFO: CC SOH calculated with SOC-aware formula "
                f"(start SOC = {soc_start_for_cc*100:.0f}%). "
                "Result is equivalent to discharging from 100%."
            )

    # ── ICA (Incremental Capacity Analysis) ─────────────────────────────
    # ICA requires a full discharge to cutoff; not useful for 15-min logs.
    # Run opportunistically — skipped silently if cellpy is unavailable.
    if result.SOH_cc_pct is not None:
        try:
            from ica_engine import compute_ica
            ica = compute_ica(seg)
            result.ica_result = ica
            # Propagate any ICA notes into the main notes list
            for n in ica.notes:
                notes.append(n)
        except ImportError:
            pass  # cellpy not installed — ICA silently skipped
        except Exception as e:
            notes.append(f"INFO: ICA skipped — {e}")

    # ── ΔSOC method — secondary short-window SOH estimator ───────────────
    #
    # Requires idle rows before AND after discharge (the "0 A start, 0 A end"
    # protocol).  Accuracy validated at ±0.1–1.1 % across all 7 test packs;
    # vs the GPR which reaches ±3 % for partial-discharge logs.
    #
    # Priority for partial discharge: CC > GPR > ΔSOC.  ΔSOC is unreliable
    # when the end OCV has not settled to equilibrium — a short rest (<120 s)
    # while the end OCV is still in the NMC plateau (>3.85 V/cell) means the
    # exponential extrapolation can be off by 30–80 mV, translating to a
    # 2–6 % SOC error and up to 25 % SOH error.
    V_ocv_end = measure_end_ocv(df)
    result.V_ocv_end_cell = round(V_ocv_end, 4) if not math.isnan(V_ocv_end) else None

    # Measure how long the battery rested after discharge (seconds).
    # Used below to decide whether the measured V_ocv_end is trustworthy.
    post_rest_s = get_post_rest_duration(df)

    # ── Short-rest plateau suppression threshold ──────────────────────────
    # If the measured post-discharge OCV is still in the NMC plateau AND the
    # rest was shorter than the required minimum, the exponential fit is
    # extrapolating too far and ΔSOC will be unreliable.  GPR is preferred.
    #
    # The required rest is tiered by how deep in the plateau V_ocv_end falls.
    # NMC relaxation has multiple time constants:
    #   Fast  (τ ≈ 5–30 s)   : ohmic + charge-transfer — captured by 2-min rest
    #   Medium(τ ≈ 100–500 s): SEI diffusion — needs 5–10 min
    #   Slow  (τ ≈ 1000–10 ks): solid-state Li diffusion — needs 10–30 min
    # In the deep plateau (>4.05 V, SOC > 80 %), the slow component dominates
    # and 2-min rest underestimates the equilibrium OCV by 15–30 mV, causing
    # a 1–2 % SOC error that translates to 10–25 % SOH error when ΔSOC ≈ 10 %.
    PLATEAU_V = 3.85  # V/cell — NMC plateau lower bound
    dsoc_short_rest_suppressed = False  # flag: ΔSOC suppressed due to short rest

    # ── IR-corrected V_ocv_end fallback ──────────────────────────────────
    # When no post-discharge rest rows exist, estimate V_ocv_end from the
    # last stable discharge samples using IR correction:
    #   V_ocv_est = V_cell_loaded + I_cell × R_DC
    # This corrects for ohmic drop but not diffusion overpotential.
    # Accuracy: typically ±30–60 mV vs ±150–300 mV for a short-rest voltage.
    # IR-corrected end OCV — plateau threshold for reliability
    # V_ocv_end is reliable for ΔSOC only when the post-discharge OCV is BELOW the
    # NMC plateau (~3.85 V/cell).  In the plateau (3.85–4.20 V), the OCV-SOC curve is
    # almost flat (dOCV/dSOC ≈ 0.35 V / 20 % ≈ 0.018 V/%), so every 10 mV of OCV
    # estimation error maps to 0.56 % SOC error.  IR correction ignores diffusion
    # overpotential (typically +40–80 mV at 0.5 C after 15 min), which causes the
    # V_ocv_end estimate to be 40–80 mV too low.  In the plateau that translates to
    # a 2–4 % SOC error, and because the ΔSOC window is often only 15–25 %, the
    # resulting SOH error can be 20–40 %.  The fix: if V_ocv_end is IR-corrected AND
    # falls in the plateau, we suppress the ΔSOC result and fall back to regression.
    IR_PLATEAU_THRESHOLD_V = 3.85  # above this = NMC plateau, IR-corrected OCV unreliable

    V_ocv_end_source = "measured"
    V_ocv_end_ir_in_plateau = False  # flag: IR-corrected AND in plateau

    if math.isnan(V_ocv_end) and result.R_dc_cell_mOhm and not math.isnan(result.R_dc_cell_mOhm):
        try:
            tail = seg.tail(min(10, len(seg)))
            V_cell_end   = float(tail["Vcell_avg"].mean())          # V/cell
            I_pack_A     = float(-tail["Current"].mean() / 1000.0)  # positive A
            I_cell_A     = I_pack_A / N_PARALLEL
            V_ocv_ir     = V_cell_end + I_cell_A * result.R_dc_cell_mOhm / 1000.0
            if 2.5 <= V_ocv_ir <= 4.25:
                V_ocv_end        = V_ocv_ir
                V_ocv_end_source = "IR-corrected"
                result.V_ocv_end_cell = round(V_ocv_ir, 4)

                if V_ocv_ir >= IR_PLATEAU_THRESHOLD_V:
                    # Plateau — diffusion overpotential dominates; ΔSOC will be unreliable.
                    V_ocv_end_ir_in_plateau = True
                    notes.append(
                        f"INFO: No post-discharge rest found — V_ocv_end estimated "
                        f"from IR correction ({V_ocv_ir:.3f} V/cell, in NMC plateau "
                        f">= {IR_PLATEAU_THRESHOLD_V} V). "
                        "IR correction does not account for diffusion overpotential "
                        "(+40–80 mV at 0.5 C), causing 2–4 % SOC error in the flat "
                        "plateau region — ΔSOC SOH suppressed. "
                        "Add >= 30 s rest at 0 A after discharge for accurate results."
                    )
                else:
                    # Below plateau — OCV curve is steep enough that IR accuracy is acceptable
                    notes.append(
                        f"INFO: No post-discharge rest found — V_ocv_end estimated "
                        f"from IR correction ({V_ocv_ir:.3f} V/cell). "
                        "Accuracy ±30–60 mV. For best results, allow ≥ 30 s rest at 0 A after discharge."
                    )
        except Exception:
            pass

    # ── Short-rest plateau suppression: check before computing ΔSOC ─────────
    # If we have a measured (not IR-corrected) V_ocv_end that is still in the
    # NMC plateau (>3.85 V) AND the rest was shorter than the tiered minimum,
    # the exponential fit is extrapolating too aggressively.  In the flat
    # plateau every 10 mV of OCV error → ~0.56 % SOC error, and because the
    # discharge window is typically only 10–25 % SOC, the resulting SOH error
    # can exceed 20 %.  Suppress ΔSOC and add a note; GPR remains as primary.
    #
    # Tiered threshold: deeper in plateau = slower OCV relaxation = more rest needed.
    if not math.isnan(V_ocv_end) and V_ocv_end >= PLATEAU_V:
        if V_ocv_end >= 4.05:
            min_rest_needed = 600.0   # 10 min — deep plateau (SOC > 80 %), slow component dominant
        elif V_ocv_end >= 3.95:
            min_rest_needed = 300.0   # 5 min — mid-plateau (SOC 70–80 %)
        else:
            min_rest_needed = 120.0   # 2 min — plateau entry (SOC < 70 %), current behaviour
    else:
        min_rest_needed = 120.0       # below plateau: 2 min is fine

    if (
        not math.isnan(V_ocv_end)
        and V_ocv_end_source == "measured"
        and V_ocv_end >= PLATEAU_V
        and post_rest_s < min_rest_needed
    ):
        dsoc_short_rest_suppressed = True
        notes.append(
            f"WARN: Post-discharge rest only {post_rest_s:.0f} s — OCV end "
            f"({V_ocv_end:.3f} V/cell) still in NMC plateau (>= {PLATEAU_V} V). "
            f"Reliable ΔSOC requires >= {min_rest_needed:.0f} s rest at this OCV level "
            "(NMC solid-state diffusion is slow in the plateau — exponential fit "
            "underestimates equilibrium OCV by 15–30 mV, causing 10–25 % SOH error "
            "when ΔSOC window is only 10 %). ΔSOC SOH suppressed. "
            "GPR result is used as primary SOH."
        )

    if not math.isnan(V_ocv) and not math.isnan(V_ocv_end) and not V_ocv_end_ir_in_plateau:
        soc_start = soc_from_ocv(V_ocv)
        soc_end   = soc_from_ocv(V_ocv_end)

        result.soc_start_pct = round(soc_start * 100.0, 1)
        result.soc_end_pct   = round(soc_end   * 100.0, 1)
        result.delta_soc_pct = round((soc_start - soc_end) * 100.0, 1)

        if dsoc_short_rest_suppressed:
            # Populate SOC fields for display but do NOT set SOH_delta_soc_pct
            result.SOH_delta_soc_pct = None
        else:
            # Get raw (unclamped) SOH to detect OCV recovery errors
            delta_soc_raw = soc_start - soc_end
            soh_ds_raw = (Q_mAh / (delta_soc_raw * DESIGN_CAP_mAh)) * 100.0 if delta_soc_raw >= 0.02 else math.nan
            soh_ds = soh_from_delta_soc(Q_mAh, soc_start, soc_end)

            # Sanity check: SOH > 105 % almost always means OCV hasn't recovered
            # (common at low SOC where the curve is steep — 50 mV error → 5–8 % SOC error)
            if not math.isnan(soh_ds_raw) and soh_ds_raw > 105.0:
                result.SOH_delta_soc_pct = None
                notes.append(
                    f"WARN: DSOC raw SOH = {soh_ds_raw:.0f} % (> 105 %) — OCV not fully "
                    f"recovered after {post_rest_s:.0f} s rest (steep OCV region or too short rest). "
                    f"DSOC suppressed; regression estimate used instead."
                )
            elif not math.isnan(soh_ds):
                result.SOH_delta_soc_pct = round(soh_ds, 1)
                notes.append(
                    f"INFO: DSOC SOH = {result.SOH_delta_soc_pct} %  "
                    f"(Q = {Q_mAh:.0f} mAh, DSOC = {result.delta_soc_pct:.1f} %, "
                    f"SOC {result.soc_start_pct:.1f} % -> {result.soc_end_pct:.1f} %, "
                    f"V_ocv_end source: {V_ocv_end_source}, rest: {post_rest_s:.0f} s)"
                )
            else:
                notes.append(
                    f"WARN: ΔSOC window too small ({result.delta_soc_pct:.1f} %) -- "
                    "discharge too short for reliable ΔSOC estimate (need >= 2 % SOC change). "
                    "Run a longer discharge pulse or start from a higher SOC."
                )
    elif V_ocv_end_ir_in_plateau:
        # Still populate SOC fields for display, but mark SOH as unavailable
        soc_start_disp = soc_from_ocv(V_ocv)
        soc_end_disp   = soc_from_ocv(V_ocv_end)
        result.soc_start_pct = round(soc_start_disp * 100.0, 1)
        result.soc_end_pct   = round(soc_end_disp   * 100.0, 1)
        result.delta_soc_pct = round((soc_start_disp - soc_end_disp) * 100.0, 1)
        result.SOH_delta_soc_pct = None  # explicitly suppressed
    else:
        if math.isnan(V_ocv_end):
            notes.append(
                "INFO: No post-discharge idle period found -- ΔSOC method unavailable. "
                "To enable accurate SOH: after discharge ends, allow >= 30 s rest at 0 A "
                "before stopping the log."
            )

    # ── Ambient temperature (from optional AuxTemp column) ────────────────
    # If the BMS log contains a column named TEMP_COL (default: "AuxTemp"),
    # the median value during the discharge segment is used to select the
    # appropriate R_dc SOC normalisation table (5 / 25 / 40 °C).
    # Any alias in TEMP_COL_ALIASES is transparently renamed by csv_parser.
    # Readings outside TEMP_VALID_RANGE [-20, 70] °C are treated as sensor
    # faults and the fallback of 25 °C is used with a warning.
    temp_for_gpr = 25.0                                   # safe default
    if TEMP_COL in df.columns:
        t_series = df[TEMP_COL].dropna()
        if len(t_series) > 0:
            t_med = float(t_series.median())
            t_lo, t_hi = TEMP_VALID_RANGE
            if t_lo <= t_med <= t_hi:
                temp_for_gpr       = t_med
                result.cell_temp_c = round(t_med, 1)
            else:
                notes.append(
                    f"WARN: AuxTemp median {t_med:.1f} °C is outside the valid "
                    f"range [{t_lo}, {t_hi}] °C — possible sensor fault. "
                    "Defaulting to 25 °C for R_dc normalisation."
                )

    # ── IDW / GPR regression fallback ────────────────────────────────────
    # Used when no post-discharge rest is logged (ΔSOC unavailable).
    # IDW uses sliding-window features (dV_dAh_norm + cell spread + SOC).
    # Falls back to GPR (single R_dc feature) when IDW training data is absent.
    if result.R_dc_cell_mOhm and not math.isnan(result.R_dc_cell_mOhm):
        R_dc = result.R_dc_cell_mOhm

        soc_for_reg = (
            result.soc_start_pct
            if result.soc_start_pct is not None and not math.isnan(result.soc_start_pct)
            else 50.0
        )

        # ── Extract window features for IDW ──────────────────────────────
        _win_feats = None
        try:
            _win_feats = extract_window_features(seg, R_dc, V_ocv, window_s)
        except Exception:
            pass

        # ── Regression fallback chain: MLR → IDW → GPR ───────────────────
        # MLR approach 2 (LOOCV RMSE 4.2 %) is more accurate than IDW (6.96 %)
        # and is always available. IDW is retained for future improvement.
        _used_mlr = False
        mlr_soh = soh_from_mlr(R_dc, soc_for_reg)
        if not math.isnan(mlr_soh):
            soh_w, soh_std = mlr_soh, 5.0   # fixed ±5 % uncertainty for MLR
            _used_mlr = True
        elif _win_feats is not None and not math.isnan(_win_feats.dV_dAh_norm):
            soh_w, soh_std = soh_from_idw(
                dV_dAh_norm          = _win_feats.dV_dAh_norm,
                soc_start_pct        = soc_for_reg,
                cell_spread_start_mV = _win_feats.cell_spread_start_mV,
                cell_spread_delta_mV = _win_feats.cell_spread_delta_mV,
            )
            if math.isnan(soh_w):
                soh_w, soh_std = soh_from_gpr(R_dc, soc_pct=soc_for_reg, temp_c=temp_for_gpr)
        else:
            soh_w, soh_std = soh_from_gpr(R_dc, soc_pct=soc_for_reg, temp_c=temp_for_gpr)

        soc_for_gpr = soc_for_reg  # keep alias for rest of block

        result.SOH_window_pct = round(soh_w, 1)
        result.window_std     = round(soh_std, 1) if not math.isnan(soh_std) else None

        # Compute once — used for confidence check, OOR warning, and log message
        rng    = SOH_TRAIN_RANGE
        r_norm = normalize_rdc_for_soc(R_dc, soc_for_gpr, temp_for_gpr)

        # Confidence from GPR std: calibrated uncertainty, not rule-based
        if not math.isnan(soh_std):
            if soh_std <= 3.0:
                result.window_confidence = "HIGH"
            elif soh_std <= 6.0:
                result.window_confidence = "MEDIUM"
            else:
                result.window_confidence = "LOW"
        else:
            # sklearn unavailable — MLR fallback, use normalised train-range rules
            r_in = rng["R_dc_norm"][0] <= r_norm <= rng["R_dc_norm"][1]
            result.window_confidence = "MEDIUM" if r_in else "LOW"

        # Out-of-training-range check — GPR/IDW only (MLR can extrapolate linearly)
        if r_norm < rng["R_dc_norm"][0] and not _used_mlr:
            # BELOW range: fresh or lightly-used pack.  GPR was trained on
            # degraded packs (SOH 71–92 %) and extrapolating to lower R_dc is
            # unreliable — the model has no data anchor and the Matern kernel
            # reverts to the training mean rather than the true SOH trend.
            # This is the dominant failure mode when starting from 100 % SOC:
            # a healthy pack has R_dc_norm ≈ 13–16 mΩ, well below the 27 mΩ floor.
            result.SOH_window_pct   = None
            result.window_std       = None
            result.window_confidence = "LOW"
            notes.append(
                f"WARN: R_DC_norm ({r_norm:.1f} mΩ/cell @ 50 % SOC ref) is BELOW "
                f"GPR training range ({rng['R_dc_norm'][0]:.0f}–"
                f"{rng['R_dc_norm'][1]:.0f} mΩ). "
                "Low R_DC indicates a fresh or healthy pack — the GPR was trained only "
                "on degraded packs (SOH 71–92 %) and cannot extrapolate into the "
                "healthy range; estimate suppressed to avoid a misleading result. "
                "For accurate SOH: (a) run a full discharge to cutoff, or "
                "(b) pre-discharge to 80 % SOC and re-run the 15-min test so that "
                "the end OCV exits the flat NMC plateau and ΔSOC becomes reliable."
            )
        elif r_norm > rng["R_dc_norm"][1]:
            result.window_confidence = "LOW"
            notes.append(
                f"INFO: R_DC_norm ({r_norm:.1f} mΩ/cell @ 50 % SOC ref) is above "
                f"GPR training range ({rng['R_dc_norm'][0]:.0f}–"
                f"{rng['R_dc_norm'][1]:.0f} mΩ) — "
                "GPR is extrapolating; uncertainty estimate may be optimistic."
            )

        # Low-SOC reliability warning — GPR training data is exclusively from
        # high-SOC measurements (SOC 77–97 %).  For a fresh or mildly aged cell,
        # SOC normalisation brings mid-SOC R_dc close to its high-SOC equivalent.
        # However, for heavily degraded cells (SOH < ~78 %), R_dc rises steeply
        # at high SOC (SEI + lithium-plating kinetics), producing R_dc_norm >>
        # R_dc_measured.  The fresh-cell normalization factors underestimate this
        # elevation, so R_dc_norm remains low and the GPR reads the cell as
        # healthier than it is.  Example: SOH=71 %, SOC=37 % → R_dc_norm=52 mΩ
        # → GPR returns ~84 % (actual: 71 %).  The same cell at SOC=77 % had
        # R_dc_norm=93 mΩ → GPR correctly returned 71 %.
        # Fix: always test from ≥ 80 % SOC for reliable GPR results.
        if soc_for_gpr < 60.0 and not _used_mlr:
            result.window_confidence = "LOW"
            notes.append(
                f"WARN: Low SOC at measurement ({soc_for_gpr:.0f} %) — GPR training "
                "data covers SOC 77–97 % only.  Fresh-cell SOC normalisation cannot "
                "fully correct R_dc for heavily degraded cells at mid/low SOC, causing "
                "GPR to overestimate SOH.  "
                "For reliable GPR results: charge battery to >= 80 % SOC, then run "
                "the 15-min discharge test.  DELTA_SOC method (if available) is "
                "unaffected by this limitation."
            )

        std_str  = f" +/- {soh_std:.1f} %" if not math.isnan(soh_std) else ""
        norm_str = f"R_DC_norm = {r_norm:.1f} mOhm/cell"
        if result.SOH_delta_soc_pct is not None:
            # ΔSOC is available AND passed all reliability checks — show GPR as
            # a cross-check.  Priority for display: CC > GPR > ΔSOC.
            notes.append(
                f"INFO: GPR cross-check = {result.SOH_window_pct}{std_str}  "
                f"(raw R_DC = {R_dc:.1f} mOhm, SOC = {soc_for_gpr:.0f} %, "
                f"{norm_str}, confidence = {result.window_confidence}). "
                "GPR is primary for partial-discharge logs; ΔSOC shown for reference."
            )
        else:
            notes.append(
                f"INFO: GPR estimate = {result.SOH_window_pct}{std_str}  "
                f"(raw R_DC = {R_dc:.1f} mOhm, SOC = {soc_for_gpr:.0f} %, "
                f"{norm_str}, confidence = {result.window_confidence})."
            )
    else:
        if result.SOH_delta_soc_pct is None:
            notes.append("WARN: Both ΔSOC and GPR estimates unavailable -- "
                         "R_DC or pre-discharge OCV missing.")

    return result
