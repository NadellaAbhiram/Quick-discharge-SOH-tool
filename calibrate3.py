"""
calibrate3.py — Extract sliding windows from full discharge logs and generate
IDW training data for config.py.

Run this script once (or after adding new discharge logs) to regenerate
the IDW_TRAINING_WINDOWS table in config.py.

Usage:
    python calibrate3.py

Output:
    - Prints LOOCV accuracy table
    - Prints the IDW_TRAINING_WINDOWS block to paste into config.py
    - Optionally patches config.py directly (set PATCH_CONFIG = True)
"""
import sys, math
sys.path.insert(0, "src")

import numpy as np
from csv_parser import load
from soh_engine import build_sliding_windows
from config import IDW_FEATURE_WEIGHTS

PATCH_CONFIG = False   # set True to auto-update config.py

# ── Known full-discharge datasets ─────────────────────────────────────────
DATASETS = [
    ("Data collection/csv/NEW_42_26010002_DISCHARGE.csv",        91.7, "NEW"),
    ("Data collection/csv/88.8_42a_EXL120183_DISCHARGE.CSV",     87.5, "88.8%"),
    ("Data collection/csv/83.3_42_EXL120186_discharge.csv",      86.8, "83.3%"),
    ("Data collection/csv/Uk_42a_EXL1206_DISCHARGE.csv",         86.4, "UK"),
    ("Data collection/csv/75_42_EXL12038_discharge.csv",         81.5, "75%"),
    ("Data collection/csv/97.7_42a_EXL120624_DISCHARGE.csv",     79.1, "79.1%"),   # label corrected
    ("Data collection/csv/77_42_EXL120644_discharge.csv",        78.1, "77%"),
    ("Data collection/csv/73_42_EXL120122_discharge.csv",        71.0, "73%"),
]

# ── Mid-SOC test files (known SOH, for validation) ─────────────────────────
VALIDATION_FILES = [
    ("Data collection/Tool  Testing data/EXL1206 - Copy.csv",    86.4, "UK-mid"),
    ("Data collection/Tool  Testing data/EXL120122 - Copy.csv",  71.0, "73%-mid"),
    ("Data collection/Tool  Testing data/EXL120186 - Copy.csv",  86.8, "83.3%-mid"),
    ("Data collection/Tool  Testing data/EXL120644 - Copy.csv",  78.1, "77%-mid"),
    ("Data collection/Tool  Testing data/EXL120106 - Copy.csv",  None, "106-mid"),  # unknown
]

TARGET_SOCS  = [95.0, 90.0, 85.0, 80.0, 75.0, 70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0, 30.0]
WINDOW_S     = 900.0


# ── Step 1: Extract sliding windows ───────────────────────────────────────
print("=" * 70)
print("STEP 1: Extract sliding windows from full discharge logs")
print("=" * 70)

all_windows = []
for path, soh, label in DATASETS:
    try:
        df = load(path)
    except Exception as e:
        print(f"  SKIP {label}: {e}")
        continue

    wins = build_sliding_windows(df, soh, target_socs=TARGET_SOCS, window_s=WINDOW_S)
    print(f"  {label:10s} (SOH={soh:.1f}%): {len(wins)} windows extracted")
    for w in wins:
        w["label"] = label
    all_windows.extend(wins)

print(f"\nTotal training windows: {len(all_windows)}")


# ── Step 2: Feature table ─────────────────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 2: Training window feature table")
print("=" * 70)

print(f"\n{'Label':12s} {'SOH%':>6s} {'SOC%':>6s} {'dV_norm':>9s} {'SpreadS':>8s} {'SpreadΔ':>8s} {'WeakDrp':>8s}")
print("-" * 70)
for w in all_windows:
    ss  = w.get('cell_spread_start_mV', math.nan)
    sd  = w.get('cell_spread_delta_mV', math.nan)
    wd  = w.get('weakest_cell_drop_mV', math.nan)
    dvn = w.get('dV_dAh_norm', math.nan)
    print(f"  {w['label']:10s} {w['known_soh']:6.1f} {w['soc_start_pct']:6.1f} "
          f"{dvn:9.4f} "
          f"{'—' if math.isnan(ss) else f'{ss:8.1f}'} "
          f"{'—' if math.isnan(sd) else f'{sd:8.1f}'} "
          f"{'—' if math.isnan(wd) else f'{wd:8.1f}'}")


# ── Step 3: IDW LOOCV with tunable weights ────────────────────────────────
print("\n" + "=" * 70)
print("STEP 3: IDW LOOCV accuracy (leave-one-battery-out)")
print("=" * 70)

def idw_predict(test_win, train_wins, weights):
    """IDW prediction for one test window against a training set."""
    # Normalise features
    feats = ["dV_dAh_norm", "soc_start_pct", "cell_spread_start_mV", "cell_spread_delta_mV"]
    std = {}
    for f in feats:
        vals = [w.get(f, math.nan) for w in train_wins]
        vals = [v for v in vals if not math.isnan(v)]
        std[f] = float(np.std(vals)) if len(vals) > 1 and np.std(vals) > 0 else 1.0

    dists = []
    sohs  = []
    for d in train_wins:
        dist_sq = 0.0
        for f, w in weights.items():
            v_t = float(test_win.get(f, math.nan))
            v_r = float(d.get(f, math.nan))
            if math.isnan(v_t) or math.isnan(v_r):
                continue
            dist_sq += w * ((v_t - v_r) / std[f]) ** 2
        dists.append(math.sqrt(dist_sq))
        sohs.append(float(d["known_soh"]))

    dists_a = np.array(dists)
    sohs_a  = np.array(sohs)
    eps     = 1e-6
    inv_d   = 1.0 / (dists_a + eps)
    return float(np.sum(inv_d * sohs_a) / np.sum(inv_d))


def loocv_battery(windows, weights):
    """Leave-one-BATTERY-out: train on all windows from other batteries, test on this one."""
    labels = sorted(set(w["label"] for w in windows))
    errors = []
    per_battery = []
    for lbl in labels:
        test_wins  = [w for w in windows if w["label"] == lbl]
        train_wins = [w for w in windows if w["label"] != lbl]
        soh_true   = test_wins[0]["known_soh"]
        # Average estimate across all windows for this battery
        preds = [idw_predict(tw, train_wins, weights) for tw in test_wins]
        est   = float(np.mean(preds))
        err   = est - soh_true
        errors.append(err)
        per_battery.append((lbl, soh_true, est, err))
    rmse = math.sqrt(np.mean(np.array(errors) ** 2))
    mae  = float(np.mean(np.abs(errors)))
    return rmse, mae, per_battery


# Grid search for best weights
print("\nGrid search for best IDW weights...")
best_rmse    = 999.0
best_weights = dict(IDW_FEATURE_WEIGHTS)

for w_dvn in [2.0, 3.0, 4.0, 5.0]:
    for w_soc in [1.0, 2.0, 3.0, 4.0]:
        for w_ss in [0.0, 0.5, 1.0, 2.0]:
            for w_sd in [0.0, 0.5, 1.0, 1.5, 2.0]:
                wts = {
                    "dV_dAh_norm":          w_dvn,
                    "soc_start_pct":        w_soc,
                    "cell_spread_start_mV": w_ss,
                    "cell_spread_delta_mV": w_sd,
                }
                rmse, _, _ = loocv_battery(all_windows, wts)
                if rmse < best_rmse:
                    best_rmse    = rmse
                    best_weights = dict(wts)

print(f"  Best LOOCV RMSE: {best_rmse:.2f}%")
print(f"  Best weights: dV_norm={best_weights['dV_dAh_norm']}, "
      f"SOC={best_weights['soc_start_pct']}, "
      f"SpreadStart={best_weights['cell_spread_start_mV']}, "
      f"SpreadDelta={best_weights['cell_spread_delta_mV']}")

_, best_mae, per_bat = loocv_battery(all_windows, best_weights)
print(f"\n  Per-battery LOOCV results:")
for lbl, true, est, err in per_bat:
    flag = " ***" if abs(err) > 5 else ""
    print(f"    {lbl:12s} true={true:5.1f}% est={est:5.1f}% err={err:+5.1f}%{flag}")
print(f"\n  RMSE={best_rmse:.2f}%  MAE={best_mae:.2f}%")


# ── Step 4: Validate against mid-SOC test files ────────────────────────────
print("\n" + "=" * 70)
print("STEP 4: Validate against mid-SOC test files")
print("=" * 70)

from soh_engine import (
    measure_ocv, get_discharge_segment, measure_surge,
    measure_surge_variable_current, extract_window_features, soc_from_ocv
)

for path, true_soh, label in VALIDATION_FILES:
    try:
        df = load(path)
    except Exception as e:
        print(f"  SKIP {label}: {e}")
        continue

    V_ocv = measure_ocv(df)
    if math.isnan(V_ocv):
        print(f"  SKIP {label}: no OCV")
        continue

    try:
        seg = get_discharge_segment(df)
    except Exception:
        print(f"  SKIP {label}: no discharge segment")
        continue

    I_arr  = -seg["Current"].values / 1000.0
    I_std  = float(np.std(I_arr))
    I_mean = float(np.mean(I_arr))
    cv     = I_std / (I_mean + 1e-3)
    if cv > 0.15:
        I_trend = float(np.polyfit(np.arange(len(I_arr)), I_arr, 1)[0])
        surge = measure_surge(seg, V_ocv) if I_trend < -0.005 and cv < 0.40 else measure_surge_variable_current(seg, V_ocv)
    else:
        surge = measure_surge(seg, V_ocv)

    R_dc = surge.R_dc_cell_mOhm
    soc_s = soc_from_ocv(V_ocv) * 100.0

    try:
        feats = extract_window_features(seg, R_dc, V_ocv, WINDOW_S)
    except Exception:
        print(f"  SKIP {label}: feature extraction failed")
        continue

    test_w = {
        "dV_dAh_norm":          feats.dV_dAh_norm,
        "soc_start_pct":        soc_s,
        "cell_spread_start_mV": feats.cell_spread_start_mV,
        "cell_spread_delta_mV": feats.cell_spread_delta_mV,
    }
    est = idw_predict(test_w, all_windows, best_weights)
    err_str = f"err={est - true_soh:+.1f}%" if true_soh is not None else "SOH unknown"
    true_str = f"{true_soh:.1f}%" if true_soh is not None else "?"
    print(f"  {label:12s} true={true_str:7s} est={est:.1f}% {err_str}")


# ── Step 5: Generate config entries ────────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 5: IDW_TRAINING_WINDOWS for config.py")
print("=" * 70)

print("\nIDW_TRAINING_WINDOWS = [")
print("    # generated by calibrate3.py")
print("    # known_soh, soc_start_pct, dV_dAh_norm, cell_spread_start_mV, cell_spread_delta_mV, weakest_cell_drop_mV, R_dc_cell_mOhm")
for w in all_windows:
    ss  = w.get('cell_spread_start_mV', math.nan)
    sd  = w.get('cell_spread_delta_mV', math.nan)
    wd  = w.get('weakest_cell_drop_mV', math.nan)
    dvn = w.get('dV_dAh_norm', math.nan)
    rdc = w.get('R_dc_cell_mOhm', math.nan)
    print(f"    {{'known_soh': {w['known_soh']:.1f}, 'soc_start_pct': {w['soc_start_pct']:.1f}, "
          f"'dV_dAh_norm': {dvn:.5f}, "
          f"'cell_spread_start_mV': {ss:.1f}, "
          f"'cell_spread_delta_mV': {sd:.1f}, "
          f"'weakest_cell_drop_mV': {wd:.1f}, "
          f"'R_dc_cell_mOhm': {rdc:.1f}}},  # {w['label']}")
print("]")

print("\nIDW_FEATURE_WEIGHTS = {")
for k, v in best_weights.items():
    print(f"    {repr(k)}: {v},")
print("}")


# ── Step 6: Optionally patch config.py ────────────────────────────────────
if PATCH_CONFIG:
    import re
    with open("src/config.py", "r") as f:
        content = f.read()

    # Replace IDW_TRAINING_WINDOWS block
    new_windows_str = "IDW_TRAINING_WINDOWS: list = [\n    # generated by calibrate3.py\n"
    for w in all_windows:
        ss  = w.get('cell_spread_start_mV', math.nan)
        sd  = w.get('cell_spread_delta_mV', math.nan)
        wd  = w.get('weakest_cell_drop_mV', math.nan)
        dvn = w.get('dV_dAh_norm', math.nan)
        rdc = w.get('R_dc_cell_mOhm', math.nan)
        new_windows_str += (
            f"    {{'known_soh': {w['known_soh']:.1f}, 'soc_start_pct': {w['soc_start_pct']:.1f}, "
            f"'dV_dAh_norm': {dvn:.5f}, "
            f"'cell_spread_start_mV': {ss:.1f}, "
            f"'cell_spread_delta_mV': {sd:.1f}, "
            f"'weakest_cell_drop_mV': {wd:.1f}, "
            f"'R_dc_cell_mOhm': {rdc:.1f}}},  # {w['label']}\n"
        )
    new_windows_str += "]"

    new_weights_str = "IDW_FEATURE_WEIGHTS: dict = {\n"
    for k, v in best_weights.items():
        new_weights_str += f"    {repr(k)}: {v},\n"
    new_weights_str += "}"

    content = re.sub(
        r"IDW_TRAINING_WINDOWS:\s*list\s*=\s*\[.*?\]",
        new_windows_str,
        content,
        flags=re.DOTALL,
    )
    content = re.sub(
        r"IDW_FEATURE_WEIGHTS:\s*dict\s*=\s*\{.*?\}",
        new_weights_str,
        content,
        flags=re.DOTALL,
    )

    with open("src/config.py", "w") as f:
        f.write(content)

    print("\nconfig.py PATCHED successfully.")
else:
    print("\nSet PATCH_CONFIG = True to auto-update config.py.")
