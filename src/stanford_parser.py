"""
stanford_parser.py — Stanford OSF P42A HCGT dataset integration.

Dataset: "High-power lithium-ion battery characterization dataset for
          stochastic battery modeling" (osf.io/9ceav)
         Phase-2 HCGT (High-Current Galvanostatic Test)
         12 fresh Molicell INR21700-P42A cells × 3 temperatures × ~39 pulses

Purpose:
  Extract R_dc vs SOC normalization factors from the raw Arbin HCGT Excel
  files and compute the P42A_RDC_SOC_NORM table used by soh_engine.py.

Usage (standalone):
    python stanford_parser.py

Usage (as module):
    from stanford_parser import compute_norm_table
    table = compute_norm_table(dataset_root)

Output:
    Per-temperature dict {temp_c: [(soc_pct, factor), ...]} ready for
    direct paste into config.py as P42A_RDC_SOC_NORM.

Algorithm:
  For each Arbin HCGT Excel file:
    1. Identify discharge pulse steps (mean current < -1A, short duration <= 300 rows).
    2. For each pulse block, find the immediately preceding rest step.
    3. Compute R_dc = (V_rest_end - V_pulse_start) / |I_pulse| (mOhm).
    4. Map cumulative Discharge_Capacity to SOC using nominal capacity.

  Normalization factor:
    R_dc_ref = mean R_dc across all cells at the 50% SOC window.
    factor(SOC) = R_dc_ref / R_dc_mean(SOC)
    R_dc_norm   = R_dc_measured * factor(SOC_measured)

  The factor converts any R_dc measurement to its 50%-SOC equivalent so the
  GPR model is independent of the SOC at which the test was run.
"""

from __future__ import annotations

import glob
import math
import os
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# ─── Dataset paths ────────────────────────────────────────────────────────

# Default dataset root — adjust if you extracted the ZIP to a different location
DEFAULT_DATASET_ROOT = Path(__file__).parent.parent / "Dataset_Molicell_P42A"

HCGT_SUBPATH = {
    5:  "phase_2/HCGT/5degC",
    25: "phase_2/HCGT/25degC",
    40: "phase_2/HCGT/40degC",
}

NOMINAL_CAP_Ah = 4.2  # Molicell P42A nominal cell capacity

# SOC anchor points for the normalization table
# These match the config.py P42A_RDC_SOC_NORM format
SOC_ANCHORS = [2, 14, 30, 46, 50, 62, 78, 95]

# SOC search window around each anchor (%) — wider at extremes
SOC_WINDOW = 8      # +/- 8% for most anchors
SOC_WINDOW_50 = 6   # tighter reference window at 50% SOC


# ─── Excel parsing helpers ─────────────────────────────────────────────────

def _get_data_sheet(sheet_names: list[str]) -> str:
    """Return the Arbin data sheet (Channel_x_y) from a workbook's sheet list."""
    for s in sheet_names:
        if s.startswith("Channel_") or s.startswith("channel_"):
            return s
    # Fallback: anything that is not the Global_Info summary sheet
    return next((s for s in sheet_names if "Global" not in s), sheet_names[0])


def _build_step_blocks(df: pd.DataFrame) -> list[tuple[int, int, int]]:
    """
    Build a sorted list of (step_index, first_row, last_row) blocks.

    The same step number can appear in multiple cycles, so we split into
    contiguous row ranges rather than grouping by step index alone.
    """
    blocks: list[tuple[int, int, int]] = []
    for step_i in df["Step_Index"].unique():
        rows = df.index[df["Step_Index"] == step_i].tolist()
        if not rows:
            continue
        bs, prev = rows[0], rows[0]
        for r in rows[1:]:
            if r - prev > 1:
                blocks.append((int(step_i), bs, prev))
                bs = r
            prev = r
        blocks.append((int(step_i), bs, prev))
    blocks.sort(key=lambda x: x[1])
    return blocks


def _block_before(blocks: list[tuple[int, int, int]], row_idx: int) -> Optional[tuple[int, int, int]]:
    """Return the block whose last_row is closest to (but before) row_idx."""
    best: Optional[tuple[int, int, int]] = None
    for blk in blocks:
        if blk[2] < row_idx:
            if best is None or blk[2] > best[2]:
                best = blk
        elif blk[1] >= row_idx:
            break
    return best


# ─── Core extraction ───────────────────────────────────────────────────────

def extract_rdc_from_file(fpath: str | Path, nominal_cap: float = NOMINAL_CAP_Ah) -> pd.DataFrame:
    """
    Extract R_dc measurements from one Arbin HCGT Excel file.

    Returns a DataFrame with columns:
        R_dc_mOhm, SOC_pct, Temp_C, I_pulse_A, V_ocv, V_pulse

    Empty DataFrame is returned if no valid pulse steps are found.
    """
    try:
        import openpyxl
    except ImportError:
        raise ImportError("openpyxl is required to parse HCGT Excel files: pip install openpyxl")

    fpath = str(fpath)
    wb = openpyxl.load_workbook(fpath, read_only=True, data_only=True)
    sheet_name = _get_data_sheet(wb.sheetnames)
    wb.close()

    df = pd.read_excel(fpath, sheet_name=sheet_name, header=0)
    df = df.reset_index(drop=True)

    # Identify temperature column (handles encoding artefacts in "Aux_Temperature")
    temp_col = next(
        (c for c in df.columns if "Temp" in c or "temp" in c),
        None,
    )
    if temp_col is None:
        raise ValueError(f"No temperature column found in {fpath}")

    # ── Identify discharge pulse steps ───────────────────────────────────
    # A pulse step has: mean current < -1 A AND <= 300 rows (excludes the
    # slow 0.2 C / C/3 discharge steps that have 800–3600 rows).
    step_stats = (
        df.groupby("Step_Index")
        .agg(n=("Current(A)", "count"), cm=("Current(A)", "mean"))
        .reset_index()
    )
    pulse_step_ids = step_stats[(step_stats.cm < -1.0) & (step_stats.n <= 300)]["Step_Index"].values

    if len(pulse_step_ids) == 0:
        return pd.DataFrame()

    # ── Locate the capacity offset ────────────────────────────────────────
    # The test begins with a characterization charge/discharge cycle, then a
    # slow discharge to set the first SOC test point.  The cumulative
    # Discharge_Capacity at the start of that slow discharge is subtracted
    # so that SOC is computed relative to the pulse-test window only.
    slow_steps = step_stats[
        (step_stats.cm.between(-2.0, -0.3)) & (step_stats.n > 800)
    ]
    if len(slow_steps) == 0:
        slow_steps = step_stats[(step_stats.cm < -0.1) & (step_stats.n > 800)]

    first_pulse = int(pulse_step_ids.min())
    candidate = slow_steps[slow_steps.Step_Index < first_pulse]
    if len(candidate) == 0:
        candidate = slow_steps

    blocks = _build_step_blocks(df)
    ref_step = int(candidate.sort_values("Step_Index").iloc[-1]["Step_Index"])
    ref_blocks = [b for b in blocks if b[0] == ref_step]
    cap_offset = float(df.loc[ref_blocks[0][1], "Discharge_Capacity(Ah)"]) if ref_blocks else 0.0

    # ── Compute R_dc for each pulse block ────────────────────────────────
    records = []
    for step_i in pulse_step_ids:
        for (_, blk_start, _blk_end) in [b for b in blocks if b[0] == step_i]:
            prev = _block_before(blocks, blk_start)
            if prev is None:
                continue

            prev_last = df.loc[prev[2]]
            # Preceding step must be a rest (|I| < 0.1 A)
            if abs(float(prev_last["Current(A)"])) > 0.1:
                continue

            V_ocv = float(prev_last["Voltage(V)"])
            pulse_first = df.loc[blk_start]
            V_pulse = float(pulse_first["Voltage(V)"])
            I_pulse = float(pulse_first["Current(A)"])

            delta_V = V_ocv - V_pulse        # positive for discharge
            delta_I = abs(I_pulse)

            if delta_I < 0.5:
                continue

            R_dc_mOhm = (delta_V / delta_I) * 1000.0
            if not (0 < R_dc_mOhm < 200):
                continue

            disch_cap = float(pulse_first["Discharge_Capacity(Ah)"])
            soc_pct = max(0.0, min(100.0, (1.0 - (disch_cap - cap_offset) / nominal_cap) * 100.0))
            temp_c = float(pulse_first[temp_col])

            records.append({
                "R_dc_mOhm": round(R_dc_mOhm, 4),
                "SOC_pct":   round(soc_pct, 2),
                "Temp_C":    round(temp_c, 3),
                "I_pulse_A": round(I_pulse, 3),
                "V_ocv":     round(V_ocv, 6),
                "V_pulse":   round(V_pulse, 6),
            })

    return pd.DataFrame(records)


# ─── Phase-1 BioLogic CSV parser ───────────────────────────────────────────

# Phase-1 subpath relative to dataset root (44 fresh P42A cells, 25 °C only)
PHASE1_SUBPATH = "phase_1"

# Phase-1 pulse protocol parameters (BioLogic Cby3 pulse test)
# The protocol interleaves C/3 discharge steps with short ~1 C pulse steps.
# Current thresholds to identify each step type:
_PHASE1_SLOW_I_MIN = -1500.0   # mA — C/3 ≈ -1366 mA (allow ±10 %)
_PHASE1_SLOW_I_MAX = -1000.0   # mA
_PHASE1_PULSE_I_MIN = -4500.0  # mA — ~1 C pulse ≈ -4100 mA
_PHASE1_PULSE_I_MAX = -3800.0  # mA
_PHASE1_MAX_PULSE_ROWS = 15    # pulse steps are short (typically 6 rows)


def extract_rdc_from_biologic(
    fpath: str | Path,
    nominal_cap: float = NOMINAL_CAP_Ah,
) -> pd.DataFrame:
    """
    Extract R_dc measurements from one Phase-1 BioLogic C/3 pulse CSV file.

    Protocol (per file):
        1. Rest at initial SOC
        2. Charge to 4.2 V (C/3)
        3. Rest
        4. Reference discharge at ~1 C to 2.5 V  → calibration capacity
        5. Rest
        6. Charge back to full
        7. Rest
        8. Alternating: C/3 slow discharge → short ~1 C pulse (repeat ~3×)

    R_dc computation:
        At each pulse step, the background current just before the pulse is
        already I_slow (C/3). The true OCV is NOT available (no rest between
        slow discharge and pulse).  Instead we use the differential resistance:

            R_dc = (V_slow_end - V_pulse_start) / (|I_pulse| - |I_slow|) * 1000

        This subtracts the IR drop already present from the C/3 current,
        isolating only the incremental ohmic drop from the pulse current step.

    SOC computation:
        The calibration reference discharge (first full discharge after initial
        rest) gives Q_cap_ref (mAh).  After the second full recharge, Q_discharge
        is tracked cumulatively.  At each pulse:

            SOC = 1 - Q_discharge_at_pulse / Q_cap_ref

    Parameters
    ----------
    fpath      : path to BioLogic CSV (index column present)
    nominal_cap: fallback capacity (Ah) if calibration discharge not found

    Returns
    -------
    DataFrame with columns: R_dc_mOhm, SOC_pct, Temp_C (=25.0), I_pulse_A
    Empty DataFrame if no valid pulse steps are found.
    """
    fpath = str(fpath)
    df = pd.read_csv(fpath, index_col=0)
    df = df.reset_index(drop=True)

    # ── Build contiguous step blocks ──────────────────────────────────────
    df["_blk"] = (df["Ns"] != df["Ns"].shift()).cumsum()
    blk_stats = (
        df.groupby("_blk")
        .agg(
            Ns=("Ns", "first"),
            mode=("mode", "first"),
            n=("Ecell/V", "count"),
            I_mean=("I/mA", "mean"),
            V_end=("Ecell/V", "last"),
            Q_dis_start=("Q discharge/mA.h", "first"),
        )
        .reset_index()
    )

    # ── Find calibration discharge (first ~1 C full discharge) ────────────
    # This is the block with I_mean ~-4100 mA AND many rows (full discharge)
    calib_blocks = blk_stats[
        (blk_stats.I_mean < -3800) &
        (blk_stats.n > 500)  # full discharge: thousands of rows
    ]
    if len(calib_blocks) == 0:
        return pd.DataFrame()
    calib_blk_id = int(calib_blocks.iloc[0]["_blk"])

    # Q_cap_ref: total discharge capacity from calibration discharge
    calib_rows = df[df["_blk"] == calib_blk_id]
    Q_cap_ref_mAh = float(calib_rows["Q discharge/mA.h"].iloc[-1] -
                          calib_rows["Q discharge/mA.h"].iloc[0])
    if Q_cap_ref_mAh < 100:
        # Q discharge resets to 0 at each step in BioLogic — use row count × I × dt
        Q_cap_ref_mAh = nominal_cap * 1000.0  # fallback

    # ── Find Q_discharge offset after re-charge ───────────────────────────
    # After calibration discharge → rest → recharge → rest, the pulse-test
    # discharge begins.  Q_discharge resets to 0 at the recharge step start.
    # We need to find the block just after the second rest following recharge.
    # The second charge block (C/3 charge, I_mean > 1000 mA) after calibration:
    charge_after_calib = blk_stats[
        (blk_stats["_blk"] > calib_blk_id) &
        (blk_stats.I_mean > 1000)
    ]
    if len(charge_after_calib) == 0:
        return pd.DataFrame()
    recharge_blk_id = int(charge_after_calib.iloc[0]["_blk"])

    # First slow-discharge block after recharge + rest
    slow_after_recharge = blk_stats[
        (blk_stats["_blk"] > recharge_blk_id) &
        (blk_stats.I_mean >= _PHASE1_SLOW_I_MIN) &
        (blk_stats.I_mean <= _PHASE1_SLOW_I_MAX)
    ]
    if len(slow_after_recharge) == 0:
        return pd.DataFrame()

    # Q_discharge value at the start of the first slow-discharge step after recharge
    first_slow_blk_id = int(slow_after_recharge.iloc[0]["_blk"])
    first_slow_rows = df[df["_blk"] == first_slow_blk_id]
    cap_offset = float(first_slow_rows["Q discharge/mA.h"].iloc[0])

    # ── Extract R_dc at each pulse ────────────────────────────────────────
    records = []
    pulse_blocks = blk_stats[
        (blk_stats["_blk"] >= first_slow_blk_id) &
        (blk_stats.I_mean >= _PHASE1_PULSE_I_MIN) &
        (blk_stats.I_mean <= _PHASE1_PULSE_I_MAX) &
        (blk_stats.n <= _PHASE1_MAX_PULSE_ROWS)
    ]

    for _, pb in pulse_blocks.iterrows():
        pulse_blk_id = int(pb["_blk"])

        # The block immediately before the pulse must be a C/3 slow discharge
        preceding = blk_stats[blk_stats["_blk"] == pulse_blk_id - 1]
        if len(preceding) == 0:
            continue
        prev = preceding.iloc[0]
        if not (_PHASE1_SLOW_I_MIN <= prev.I_mean <= _PHASE1_SLOW_I_MAX):
            continue  # preceding block is not C/3 discharge — skip

        # V and I at end of preceding C/3 discharge
        prev_rows = df[df["_blk"] == int(prev["_blk"])]
        V_slow_end = float(prev_rows["Ecell/V"].iloc[-1])
        I_slow_mA  = float(prev_rows["I/mA"].iloc[-1])

        # V and I at start of pulse
        pulse_rows = df[df["_blk"] == pulse_blk_id]
        V_pulse    = float(pulse_rows["Ecell/V"].iloc[0])
        I_pulse_mA = float(pulse_rows["I/mA"].iloc[0])

        delta_V = V_slow_end - V_pulse          # voltage drop at current step
        delta_I = abs(I_pulse_mA) - abs(I_slow_mA)   # incremental current (mA)

        if delta_I < 500 or delta_V <= 0:
            continue

        R_dc_mOhm = (delta_V / delta_I) * 1000.0 * 1000.0  # V/mA → mOhm
        if not (0 < R_dc_mOhm < 200):
            continue

        # SOC at pulse (mid-pulse Q)
        Q_at_pulse = float(pulse_rows["Q discharge/mA.h"].iloc[0])
        soc_pct = max(0.0, min(100.0,
            (1.0 - (Q_at_pulse - cap_offset) / Q_cap_ref_mAh) * 100.0
        ))

        records.append({
            "R_dc_mOhm": round(R_dc_mOhm, 4),
            "SOC_pct":   round(soc_pct, 2),
            "Temp_C":    25.0,   # Phase-1 is room temperature only
            "I_pulse_A": round(I_pulse_mA / 1000.0, 3),
        })

    df.drop(columns=["_blk"], inplace=True)
    return pd.DataFrame(records)


def load_phase1_biologic(
    dataset_root: str | Path = DEFAULT_DATASET_ROOT,
    verbose: bool = True,
) -> pd.DataFrame:
    """
    Load all Phase-1 BioLogic CSV pulse test files (44 fresh P42A cells, 25 °C).

    Returns a single DataFrame with columns:
        R_dc_mOhm, SOC_pct, Temp_C (=25.0), I_pulse_A, cell_id
    """
    dataset_root = Path(dataset_root)
    folder = dataset_root / PHASE1_SUBPATH
    files = sorted(glob.glob(str(folder / "*.csv")))

    if not files:
        if verbose:
            print(f"  Phase-1: no .csv files found in {folder}")
        return pd.DataFrame()

    if verbose:
        print(f"\nLoading Phase-1 BioLogic data from: {folder}")

    dfs: list[pd.DataFrame] = []
    for fpath in files:
        fname = os.path.basename(fpath)
        parts = fname.split("_")
        cell_id = parts[1] if len(parts) > 1 else fname
        try:
            rdf = extract_rdc_from_biologic(fpath)
            if len(rdf):
                rdf["cell_id"] = cell_id
                dfs.append(rdf)
            if verbose:
                n = len(rdf)
                suffix = "" if n > 0 else " (no valid pulses)"
                print(f"    {fname}: {n} pulses{suffix}")
        except Exception as e:
            if verbose:
                print(f"    {fname}: ERROR — {e}")

    if not dfs:
        return pd.DataFrame()
    return pd.concat(dfs, ignore_index=True)


# ─── Batch processing ──────────────────────────────────────────────────────

def load_all_hcgt(
    dataset_root: str | Path = DEFAULT_DATASET_ROOT,
    temperatures: list[int] = (5, 25, 40),
    verbose: bool = True,
) -> dict[int, pd.DataFrame]:
    """
    Load all HCGT Excel files for the given temperatures.

    Returns dict {temp_c: DataFrame} where each DataFrame has columns:
        R_dc_mOhm, SOC_pct, Temp_C, I_pulse_A, cell_id
    """
    dataset_root = Path(dataset_root)
    result: dict[int, pd.DataFrame] = {}

    for temp in temperatures:
        sub = HCGT_SUBPATH.get(temp)
        if sub is None:
            continue
        # Support both / and \ separators
        folder = dataset_root / sub.replace("/", os.sep)
        files = sorted(glob.glob(str(folder / "*.xlsx")))

        if not files:
            if verbose:
                print(f"  {temp}degC: no .xlsx files found in {folder}")
            continue

        dfs: list[pd.DataFrame] = []
        for fpath in files:
            fname = os.path.basename(fpath)
            # Extract cell ID from filename: "20240418_A2_HCGT.xlsx" -> "A2"
            parts = fname.split("_")
            cell_id = parts[1] if len(parts) > 1 else fname
            try:
                rdf = extract_rdc_from_file(fpath)
                if len(rdf):
                    rdf["cell_id"] = cell_id
                    dfs.append(rdf)
                if verbose:
                    print(f"    {fname}: {len(rdf)} pulses", end="")
                    if len(rdf) == 0:
                        print(" (no valid pulses found)")
                    else:
                        print()
            except Exception as e:
                if verbose:
                    print(f"    {fname}: ERROR — {e}")

        if dfs:
            result[temp] = pd.concat(dfs, ignore_index=True)

    return result


# ─── Normalization factor computation ──────────────────────────────────────

def compute_norm_table(
    dataset_root: str | Path = DEFAULT_DATASET_ROOT,
    temperatures: list[int] = (5, 25, 40),
    soc_anchors: list[int] = SOC_ANCHORS,
    include_phase1: bool = False,
    verbose: bool = True,
) -> dict[int, list[tuple[int, float]]]:
    """
    Compute the P42A R_dc SOC normalisation factors from raw HCGT data.

    For each temperature, returns a list of (soc_pct, factor) tuples.

    factor(SOC, T) = R_dc_fresh(50% SOC, T) / R_dc_fresh(SOC, T)

    Parameters
    ----------
    dataset_root  : path to the extracted Dataset_Molicell_P42A folder
    temperatures  : list of temperatures to process (default: [5, 25, 40])
    soc_anchors   : SOC levels (%) at which to compute factors
    include_phase1: if True, attempt to merge Phase-1 BioLogic data into the
                    25 °C table.  DEFAULT FALSE.
                    WARNING: Phase-1 uses a differential C/3→1 C step pulse
                    (incremental ΔI = 2.7 A), NOT a DC pulse from rest.
                    This gives a systematically flatter R_dc vs SOC curve
                    (factor ~1.000 at all SOC vs ~0.96–1.00 in Phase-2) and
                    ~20 % higher cell-to-cell variability.  Merging Phase-1
                    into the normalization table DEGRADES accuracy.
                    Use load_phase1_biologic() directly for inspection only.
    verbose       : print progress and results

    Returns
    -------
    dict {temp_c: [(soc_pct, factor), ...]}  — config.py-ready format
    """
    if verbose:
        print(f"\nLoading HCGT data from: {dataset_root}")

    data = load_all_hcgt(dataset_root, temperatures, verbose=verbose)

    # Optionally merge Phase-1 BioLogic data into 25 °C pool
    if include_phase1 and 25 in temperatures:
        phase1_df = load_phase1_biologic(dataset_root, verbose=verbose)
        if len(phase1_df) > 0:
            # Keep only R_dc_mOhm, SOC_pct, Temp_C columns for compatibility
            phase1_df = phase1_df[["R_dc_mOhm", "SOC_pct", "Temp_C"]].copy()
            if 25 in data:
                data[25] = pd.concat(
                    [data[25][["R_dc_mOhm", "SOC_pct", "Temp_C"]],
                     phase1_df],
                    ignore_index=True,
                )
            else:
                data[25] = phase1_df
            if verbose:
                print(f"  Phase-1 merged: {len(phase1_df)} additional 25 degC measurements")

    norm_table: dict[int, list[tuple[int, float]]] = {}

    for temp in temperatures:
        if temp not in data:
            continue
        master = data[temp]

        # Reference R_dc at 50% SOC (tight window: 44-56%)
        ref = master[(master.SOC_pct >= 44) & (master.SOC_pct <= 56)]
        if len(ref) < 5:
            ref = master[(master.SOC_pct >= 40) & (master.SOC_pct <= 60)]
        R_dc_50 = float(ref.R_dc_mOhm.mean())
        n_ref = len(ref)

        if verbose:
            print(f"\n{temp}degC  R_dc(50% SOC ref) = {R_dc_50:.3f} mOhm  (N={n_ref})")
            print(f"  {'SOC%':6s}  {'R_dc(mean)':12s}  {'N':5s}  {'factor':8s}")

        rows: list[tuple[int, float]] = []
        for soc_a in soc_anchors:
            window = SOC_WINDOW_50 if soc_a == 50 else SOC_WINDOW
            subset = master[
                (master.SOC_pct >= soc_a - window) &
                (master.SOC_pct <= soc_a + window)
            ]
            if len(subset) < 3:
                # Widen window if few samples (e.g. for very low/high SOC)
                window = 15
                subset = master[
                    (master.SOC_pct >= soc_a - window) &
                    (master.SOC_pct <= soc_a + window)
                ]
            if len(subset) < 1:
                continue

            R_mean = float(subset.R_dc_mOhm.mean())
            # Reference SOC=50 -> factor = 1.000 by definition
            factor = 1.000 if soc_a == 50 else round(R_dc_50 / R_mean, 3)
            rows.append((soc_a, factor))

            if verbose:
                print(f"  {soc_a:5d}%  {R_mean:10.3f}     {len(subset):5d}  {factor:.3f}")

        norm_table[temp] = rows

    return norm_table


def print_config_snippet(norm_table: dict[int, list[tuple[int, float]]]) -> None:
    """Print the norm table as a config.py-ready Python dict snippet."""
    print("\n# ── P42A_RDC_SOC_NORM snippet for config.py ────────────────────")
    print("P42A_RDC_SOC_NORM: dict[int, list[tuple[float, float]]] = {")
    for temp in sorted(norm_table.keys()):
        rows = norm_table[temp]
        print(f"    {temp}: [")
        for soc, fac in rows:
            print(f"        ({soc:3d},  {fac:.3f}),")
        print("    ],")
    print("}")


# ─── Entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    root = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DATASET_ROOT
    # Phase-1 is excluded by default (incompatible measurement protocol).
    # Pass --with-phase1 to inspect what merging would change.
    with_phase1 = "--with-phase1" in sys.argv
    if with_phase1:
        print("WARNING: --with-phase1 active. Phase-1 data uses differential")
        print("  C/3->1C pulses and is NOT compatible with Phase-2 HCGT normalization.")
        print("  Results shown for inspection only — do NOT paste into config.py.")
    table = compute_norm_table(dataset_root=root, include_phase1=with_phase1, verbose=True)
    print_config_snippet(table)
    print("\nDone.")
