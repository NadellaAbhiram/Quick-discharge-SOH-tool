"""
HCGT (High-Current Galvanostatic Test) R_dc vs SOC Extraction Script
Dataset: Molicell P42A, Phase 2
Temperatures: 5degC, 25degC, 40degC

Protocol understanding:
  - Steps 1-9 (Cycle 1): Characterization charge/discharge cycle
  - Step 10 (Cycle 1): First slow discharge to set first SOC test point
  - Pulse sequence: rest -> 2A discharge -> rest -> 4A -> ... -> 32A discharge pulses
  - Repeated at multiple SOC levels by slow discharge between pulse blocks

R_dc calculation:
  R_dc = (V_OCV - V_pulse_start) / |I_pulse|
  where V_OCV is the last voltage of the immediately preceding rest step (row-index adjacent)
"""

import pandas as pd
import numpy as np
import glob
import os

NOMINAL_CAP = 4.2  # Ah (Molicell P42A nominal capacity)

TEMP_FOLDERS = {
    5:  r"C:\Users\NKSAbhiram\OneDrive - aus.co.in\BMS\SOH Tool\Dataset_Molicell_P42A\phase_2\HCGT\5degC",
    25: r"C:\Users\NKSAbhiram\OneDrive - aus.co.in\BMS\SOH Tool\Dataset_Molicell_P42A\phase_2\HCGT\25degC",
    40: r"C:\Users\NKSAbhiram\OneDrive - aus.co.in\BMS\SOH Tool\Dataset_Molicell_P42A\phase_2\HCGT\40degC",
}


def get_sheet_name(wb_sheetnames):
    """Return the data sheet name from a list of sheet names."""
    for s in wb_sheetnames:
        if s.startswith("Channel_") or s.startswith("channel_"):
            return s
    # Fallback: return anything that is not Global_Info
    for s in wb_sheetnames:
        if "Global" not in s:
            return s
    return wb_sheetnames[0]


def extract_rdc_from_file(fpath, nominal_cap=NOMINAL_CAP):
    """
    Read one Arbin HCGT Excel file and return a DataFrame of R_dc measurements.

    Returns columns:
        Step_Index, I_pulse_A, V_ocv, V_pulse, R_dc_mOhm, Disch_Cap_Ah, SOC_pct, Temp_C
    """
    import openpyxl
    wb = openpyxl.load_workbook(fpath, read_only=True, data_only=True)
    sheet = get_sheet_name(wb.sheetnames)
    wb.close()

    df = pd.read_excel(fpath, sheet_name=sheet, header=0)
    df = df.reset_index(drop=True)

    # Find temperature column
    temp_cols = [c for c in df.columns if "Temp" in c or "temp" in c]
    if not temp_cols:
        raise ValueError(f"No temperature column found in {fpath}")
    temp_col = temp_cols[0]

    # ----------------------------------------------------------------
    # Identify discharge pulse steps
    # A discharge pulse step has: mean current < -1 A AND <= 300 rows
    # (excludes the slow 0.8A discharge steps which have ~900-3600 rows)
    # ----------------------------------------------------------------
    step_grp = df.groupby("Step_Index").agg(
        n=("Current(A)", "count"),
        curr_mean=("Current(A)", "mean"),
    ).reset_index()
    pulse_step_indices = step_grp[
        (step_grp["curr_mean"] < -1.0) & (step_grp["n"] <= 300)
    ]["Step_Index"].values

    if len(pulse_step_indices) == 0:
        return pd.DataFrame()

    # ----------------------------------------------------------------
    # Build a map: step_index -> list of (start_row, end_row) sorted by row
    # (same step number can appear in multiple cycles, so use row ranges)
    # ----------------------------------------------------------------
    step_row_ranges = []
    for step_i in df["Step_Index"].unique():
        rows = df.index[df["Step_Index"] == step_i].tolist()
        # Split into contiguous blocks (different cycles may re-use step numbers)
        if not rows:
            continue
        block_start = rows[0]
        prev = rows[0]
        for r in rows[1:]:
            if r - prev > 1:  # gap → new block
                step_row_ranges.append((step_i, block_start, prev))
                block_start = r
            prev = r
        step_row_ranges.append((step_i, block_start, prev))
    # Sort by start row
    step_row_ranges.sort(key=lambda x: x[1])

    # Build a lookup: for each row, which block does it belong to
    # (for fast preceding-block lookup)
    # Instead: build list of blocks sorted by start_row
    blocks = step_row_ranges  # list of (step_i, start, end)

    def find_block_before(row_idx):
        """Return the block that ends immediately before row_idx."""
        result = None
        for blk in blocks:
            if blk[2] < row_idx:
                if result is None or blk[2] > result[2]:
                    result = blk
            elif blk[1] >= row_idx:
                break
        return result

    # ----------------------------------------------------------------
    # Capacity offset: cumulative Discharge_Capacity when test pulse phase begins
    # = value at first row of the first slow discharge after characterization
    # Heuristic: first row where step_index == 10 (or the first slow discharge step)
    # Fallback: find first step where curr_mean < -0.5 and curr_mean > -2.0 and n > 800
    # ----------------------------------------------------------------
    slow_steps = step_grp[(step_grp["curr_mean"].between(-2.0, -0.3)) & (step_grp["n"] > 800)]
    if len(slow_steps) == 0:
        slow_steps = step_grp[(step_grp["curr_mean"] < -0.1) & (step_grp["n"] > 800)]

    # The FIRST slow discharge that precedes the first pulse block
    # We want the slow discharge step that is closest (from above) to the first pulse block
    first_pulse_step = pulse_step_indices.min()

    # Find slow discharge steps with step index < first_pulse_step
    candidate_slow = slow_steps[slow_steps["Step_Index"] < first_pulse_step]
    if len(candidate_slow) == 0:
        candidate_slow = slow_steps

    # Use the last slow discharge step before the first pulse block
    last_slow_before_pulses = candidate_slow.sort_values("Step_Index").iloc[-1]["Step_Index"]

    # Find the row range of that step
    matching_blocks = [b for b in blocks if b[0] == last_slow_before_pulses]
    if not matching_blocks:
        cap_offset = 0.0
    else:
        cap_offset = df.loc[matching_blocks[0][1], "Discharge_Capacity(Ah)"]

    # ----------------------------------------------------------------
    # Compute R_dc for each discharge pulse block
    # ----------------------------------------------------------------
    results = []

    for step_i in pulse_step_indices:
        # Find all blocks for this step
        pulse_blocks = [b for b in blocks if b[0] == step_i]

        for (_, blk_start, blk_end) in pulse_blocks:
            # Find the immediately preceding block
            prev_blk = find_block_before(blk_start)
            if prev_blk is None:
                continue

            prev_step_i, prev_start, prev_end = prev_blk

            # Preceding block must be a rest (current ≈ 0)
            prev_last_row = df.loc[prev_end]
            if abs(prev_last_row["Current(A)"]) > 0.1:
                continue

            V_ocv = prev_last_row["Voltage(V)"]
            I_rest = prev_last_row["Current(A)"]

            # First row of pulse block
            pulse_first_row = df.loc[blk_start]
            V_pulse = pulse_first_row["Voltage(V)"]
            I_pulse = pulse_first_row["Current(A)"]

            delta_V = V_ocv - V_pulse  # Should be positive for discharge
            delta_I = abs(I_pulse - I_rest)  # Should be > 0

            if delta_I < 0.5:
                continue

            R_dc_mOhm = (delta_V / delta_I) * 1000.0

            # Only keep physically plausible R_dc values
            if R_dc_mOhm < 0 or R_dc_mOhm > 200:
                continue

            disch_cap = pulse_first_row["Discharge_Capacity(Ah)"]
            soc_pct = max(0.0, (1.0 - (disch_cap - cap_offset) / nominal_cap) * 100.0)
            soc_pct = min(soc_pct, 100.0)

            temp_c = pulse_first_row[temp_col]

            results.append({
                "Step_Index":    int(step_i),
                "I_pulse_A":     round(float(I_pulse), 3),
                "V_ocv":         round(float(V_ocv), 6),
                "V_pulse":       round(float(V_pulse), 6),
                "R_dc_mOhm":     round(float(R_dc_mOhm), 4),
                "Disch_Cap_Ah":  round(float(disch_cap), 5),
                "SOC_pct":       round(float(soc_pct), 2),
                "Temp_C":        round(float(temp_c), 3),
            })

    return pd.DataFrame(results)


# ============================================================
# MAIN PROCESSING LOOP
# ============================================================

all_results = []
file_counts = {}
cell_ids_per_temp = {}

for temp_c_nominal, folder in TEMP_FOLDERS.items():
    xlsx_files = sorted(glob.glob(os.path.join(folder, "*.xlsx")))
    file_counts[temp_c_nominal] = len(xlsx_files)
    cell_ids = []

    print(f"\n{'='*60}")
    print(f"Temperature: {temp_c_nominal}degC  |  Folder: {folder}")
    print(f"Files found: {len(xlsx_files)}")

    for fpath in xlsx_files:
        fname = os.path.basename(fpath)
        cell_id = fname.split("_HCGT")[0]  # e.g. "20240422_A13"
        cell_ids.append(cell_id)
        print(f"  Processing: {fname} ... ", end="")

        try:
            rdf = extract_rdc_from_file(fpath)
            if len(rdf) == 0:
                print("NO PULSES FOUND")
                continue
            rdf["temperature_nominal"] = temp_c_nominal
            rdf["cell_id"] = cell_id
            rdf["file"] = fname
            all_results.append(rdf)
            print(f"OK — {len(rdf)} pulse measurements")
        except Exception as e:
            print(f"ERROR: {e}")

    cell_ids_per_temp[temp_c_nominal] = cell_ids

# ============================================================
# COMBINE AND SUMMARIZE
# ============================================================

if not all_results:
    print("\nNo data extracted!")
    exit()

master = pd.concat(all_results, ignore_index=True)
print(f"\n\nTotal pulse measurements extracted: {len(master)}")
print(f"R_dc overall range: {master['R_dc_mOhm'].min():.2f} – {master['R_dc_mOhm'].max():.2f} mOhm")

# ============================================================
# SOC BINNING (5% bins)
# ============================================================
bins = list(range(0, 105, 5))  # 0,5,10,...,100
labels = [f"{b}-{b+5}" for b in bins[:-1]]
master["SOC_bin"] = pd.cut(master["SOC_pct"], bins=bins, labels=labels, right=True, include_lowest=True)

print("\n\n" + "="*70)
print("RESULTS: R_dc vs SOC by Temperature")
print("="*70)

for temp in [25, 5, 40]:
    tdf = master[master["temperature_nominal"] == temp]
    if len(tdf) == 0:
        print(f"\nNo data for {temp}degC")
        continue

    binned = tdf.groupby("SOC_bin", observed=True).agg(
        n_measurements=("R_dc_mOhm", "count"),
        R_dc_mean=("R_dc_mOhm", "mean"),
        R_dc_std=("R_dc_mOhm", "std"),
        SOC_mid=("SOC_pct", "mean"),
    ).reset_index()

    n_files = len(tdf["cell_id"].unique())
    rdc_min = tdf["R_dc_mOhm"].min()
    rdc_max = tdf["R_dc_mOhm"].max()
    n_total = len(tdf)

    print(f"\n{'-'*60}")
    print(f"Temperature: {temp} degC")
    print(f"  Files parsed: {file_counts[temp]}  |  Cells: {n_files}")
    print(f"  Total pulse measurements: {n_total}")
    print(f"  R_dc range: {rdc_min:.2f} - {rdc_max:.2f} mOhm")
    print(f"\n  SOC bin (%)  |  SOC_mid (%)  |  R_dc_mean (mOhm)  |  R_dc_std  |  N")
    print(f"  {'-'*65}")
    for _, row in binned.iterrows():
        if pd.isna(row["SOC_bin"]) or row["n_measurements"] == 0:
            continue
        print(f"  {str(row['SOC_bin']):12s}  |  {row['SOC_mid']:9.1f}    |  {row['R_dc_mean']:15.3f}   |  {row['R_dc_std'] if not pd.isna(row['R_dc_std']) else 0:8.3f}   |  {int(row['n_measurements'])}")

# ============================================================
# PRINT CLEAN TABLE FOR REPORTING
# ============================================================
print("\n\n" + "="*70)
print("CLEAN TABLE: SOC_pct vs R_dc_mOhm_mean  (per temperature)")
print("="*70)

for temp in [25, 5, 40]:
    tdf = master[master["temperature_nominal"] == temp]
    if len(tdf) == 0:
        continue
    binned = tdf.groupby("SOC_bin", observed=True).agg(
        n=("R_dc_mOhm", "count"),
        R_dc_mean=("R_dc_mOhm", "mean"),
        SOC_mid=("SOC_pct", "mean"),
    ).reset_index()
    binned = binned[binned["n"] > 0].sort_values("SOC_mid", ascending=False)

    print(f"\n--- {temp}degC ---")
    print(f"{'SOC_bin':12s}  {'SOC_mid%':9s}  {'R_dc_mOhm_mean':15s}  {'N':4s}")
    print("-" * 50)
    for _, row in binned.iterrows():
        print(f"{str(row['SOC_bin']):12s}  {row['SOC_mid']:9.1f}  {row['R_dc_mean']:15.3f}  {int(row['n']):4d}")

# Summary
print("\n\n" + "="*70)
print("SUMMARY")
print("="*70)
for temp in [5, 25, 40]:
    tdf = master[master["temperature_nominal"] == temp]
    if len(tdf) == 0:
        continue
    print(f"\n{temp}degC:")
    print(f"  Files: {file_counts[temp]}, Cells parsed: {len(tdf['cell_id'].unique())}")
    print(f"  Min R_dc: {tdf['R_dc_mOhm'].min():.3f} mOhm")
    print(f"  Max R_dc: {tdf['R_dc_mOhm'].max():.3f} mOhm")
    print(f"  Total pulse measurements: {len(tdf)}")

print("\nDone.")
