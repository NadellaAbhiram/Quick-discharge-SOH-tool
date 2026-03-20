"""
Calibration script — extract features from all available discharge CSVs
and test SOH estimation accuracy with leave-one-out cross-validation.
"""
import sys, math
sys.path.insert(0, "src")

import numpy as np
import pandas as pd
from csv_parser import load
from soh_engine import (
    measure_ocv, get_discharge_segment, measure_surge,
    measure_surge_variable_current, extract_window_features,
    ir_correct, soc_from_ocv, ocv_slope_at
)
from config import N_PARALLEL, SURGE_SKIP, SURGE_AVG

# ── Known datasets ────────────────────────────────────────────────────
# (file_path, known_SOH_cc, label)
DATASETS = [
    ("Data collection/csv/NEW_42_26010002_DISCHARGE.csv",        91.7, "NEW"),
    ("Data collection/csv/88.8_42a_EXL120183_DISCHARGE.CSV",     87.5, "88.8%"),
    ("Data collection/csv/83.3_42_EXL120186_discharge.csv",      86.8, "83.3%"),
    ("Data collection/csv/Uk_42a_EXL1206_DISCHARGE.csv",         86.4, "UK"),
    ("Data collection/csv/75_42_EXL12038_discharge.csv",         81.5, "75%"),
    ("Data collection/csv/97.7_42a_EXL120624_DISCHARGE.csv",     79.0, "97.7%"),
    ("Data collection/csv/77_42_EXL120644_discharge.csv",        78.1, "77%"),
    ("Data collection/csv/73_42_EXL120122_discharge.csv",        71.0, "73%"),
]

# Mid-SOC test files (15-min windows cut from different SOC start points)
MID_SOC_DATASETS = [
    ("Data collection/Tool  Testing data/EXL1206 - Copy.csv",    86.4, "UK-mid"),
    ("Data collection/Tool  Testing data/EXL120122 - Copy.csv",  71.0, "73%-mid"),
    ("Data collection/Tool  Testing data/EXL120186 - Copy.csv",  86.8, "83.3%-mid"),
]


def extract_features(file_path, label):
    """Extract all features from a single file."""
    try:
        df = load(file_path)
    except Exception as e:
        print(f"  SKIP {label}: {e}")
        return None

    V_ocv = measure_ocv(df)
    if math.isnan(V_ocv):
        print(f"  SKIP {label}: no OCV")
        return None

    try:
        seg = get_discharge_segment(df)
    except Exception as e:
        print(f"  SKIP {label}: {e}")
        return None

    # Current profile
    I_arr = -seg["Current"].values / 1000.0
    I_std = float(np.std(I_arr))
    I_mean = float(np.mean(I_arr))
    cv = I_std / (I_mean + 1e-3)

    if cv > 0.15:
        I_trend = float(np.polyfit(np.arange(len(I_arr)), I_arr, 1)[0])
        if I_trend < -0.005 and cv < 0.40:
            surge = measure_surge(seg, V_ocv)
        else:
            surge = measure_surge_variable_current(seg, V_ocv)
    else:
        surge = measure_surge(seg, V_ocv)

    R_dc = surge.R_dc_cell_mOhm
    I_stable = surge.I_stable_A

    # Window features
    try:
        feats = extract_window_features(seg, R_dc, V_ocv, 900.0)
    except Exception as e:
        print(f"  SKIP {label} window: {e}")
        return None

    soc_pct = soc_from_ocv(V_ocv) * 100.0

    return {
        "label": label,
        "V_ocv": round(V_ocv, 4),
        "SOC%": round(soc_pct, 1),
        "R_dc": round(R_dc, 1),
        "I_stable_A": round(I_stable, 2),
        "dV_dAh": round(feats.dV_dAh, 4),
        "dV_dAh_norm": round(feats.dV_dAh_norm, 4),
        "delta_V_500": round(feats.delta_V_500_mV, 1) if not math.isnan(feats.delta_V_500_mV) else None,
        "Q_win_mAh": round(feats.Q_win_mAh, 0),
        "confidence": feats.confidence,
    }


def idw_estimate(features_vec, weights, ref_soh, ref_feat):
    """IDW with given weights and reference table."""
    f_mean = np.nanmean(ref_feat, axis=0)
    f_scale = np.nanstd(ref_feat, axis=0)
    f_scale[f_scale == 0] = 1.0

    f_norm = (features_vec - f_mean) / f_scale
    r_norm = (ref_feat - f_mean) / f_scale

    dists = np.array([
        np.sqrt(np.nansum(weights * (f_norm - r_norm[i]) ** 2))
        for i in range(len(ref_feat))
    ])

    eps = 1e-6
    inv_d = 1.0 / (dists + eps)
    return float(np.sum(inv_d * ref_soh) / np.sum(inv_d))


print("=" * 70)
print("STEP 1: Extract features from ALL datasets")
print("=" * 70)

all_data = []

print("\n--- Full discharge files (high SOC start) ---")
for path, soh, label in DATASETS:
    print(f"Processing {label}...")
    feat = extract_features(path, label)
    if feat:
        feat["known_SOH"] = soh
        feat["dataset"] = "full"
        all_data.append(feat)
        print(f"  OCV={feat['V_ocv']:.3f}V SOC={feat['SOC%']:.1f}% R_DC={feat['R_dc']:.1f} "
              f"dV_norm={feat['dV_dAh_norm']:.4f} dV500={feat['delta_V_500']} Q={feat['Q_win_mAh']}")

print("\n--- Mid-SOC test files ---")
for path, soh, label in MID_SOC_DATASETS:
    print(f"Processing {label}...")
    feat = extract_features(path, label)
    if feat:
        feat["known_SOH"] = soh
        feat["dataset"] = "mid-soc"
        all_data.append(feat)
        print(f"  OCV={feat['V_ocv']:.3f}V SOC={feat['SOC%']:.1f}% R_DC={feat['R_dc']:.1f} "
              f"dV_norm={feat['dV_dAh_norm']:.4f} dV500={feat['delta_V_500']} Q={feat['Q_win_mAh']}")


print("\n" + "=" * 70)
print("STEP 2: Full feature table")
print("=" * 70)

print(f"\n{'Label':12s} {'SOH%':>6s} {'SOC%':>6s} {'V_ocv':>7s} {'R_dc':>7s} {'dV_norm':>9s} {'dV500':>7s} {'Q_mAh':>7s} {'Conf':>6s}")
print("-" * 80)
for d in all_data:
    dv500 = f"{d['delta_V_500']:.1f}" if d['delta_V_500'] is not None else "N/A"
    print(f"{d['label']:12s} {d['known_SOH']:6.1f} {d['SOC%']:6.1f} {d['V_ocv']:7.3f} {d['R_dc']:7.1f} "
          f"{d['dV_dAh_norm']:9.4f} {dv500:>7s} {d['Q_win_mAh']:7.0f} {d['confidence']:>6s}")


print("\n" + "=" * 70)
print("STEP 3: Test different IDW strategies")
print("=" * 70)

# Build reference arrays from all data
full_data = [d for d in all_data if d["dataset"] == "full"]
all_entries = all_data

# Strategy A: Current approach (all full-discharge, 4 features)
print("\n--- Strategy A: Current IDW (full-charge refs only, 4 features) ---")
ref_soh_A = np.array([d["known_SOH"] for d in full_data])
ref_feat_A = np.array([
    [d["dV_dAh_norm"], d["delta_V_500"] or 0, d["V_ocv"], d["R_dc"]]
    for d in full_data
])
weights_A = np.array([3.0, 1.0, 0.3, 1.5])

for d in all_entries:
    fv = np.array([d["dV_dAh_norm"], d["delta_V_500"] or 0, d["V_ocv"], d["R_dc"]])
    est = idw_estimate(fv, weights_A, ref_soh_A, ref_feat_A)
    err = est - d["known_SOH"]
    print(f"  {d['label']:12s} known={d['known_SOH']:5.1f}% est={est:5.1f}% err={err:+5.1f}%")


# Strategy B: SOC-aware IDW — include SOC as heavy-weighted dimension
print("\n--- Strategy B: SOC-aware IDW (all refs, SOC as dimension, R_DC heavy) ---")
ref_soh_B = np.array([d["known_SOH"] for d in all_entries])
ref_feat_B = np.array([
    [d["R_dc"], d["dV_dAh_norm"], d["SOC%"]]
    for d in all_entries
])

# Leave-one-out cross-validation
best_err = 999
best_weights = None
for w_rdc in [2.0, 3.0, 4.0, 5.0]:
    for w_dvn in [1.0, 2.0, 3.0]:
        for w_soc in [2.0, 3.0, 4.0, 5.0]:
            weights_test = np.array([w_rdc, w_dvn, w_soc])
            total_err = 0
            for i in range(len(all_entries)):
                # Leave one out
                mask = np.ones(len(all_entries), dtype=bool)
                mask[i] = False
                fv = ref_feat_B[i]
                est = idw_estimate(fv, weights_test, ref_soh_B[mask], ref_feat_B[mask])
                total_err += (est - all_entries[i]["known_SOH"]) ** 2
            rmse = math.sqrt(total_err / len(all_entries))
            if rmse < best_err:
                best_err = rmse
                best_weights = weights_test.copy()

print(f"  Best weights: R_dc={best_weights[0]}, dV_norm={best_weights[1]}, SOC={best_weights[2]}")
print(f"  Best LOOCV RMSE: {best_err:.2f}%")

# Show per-battery estimates with best weights
print(f"\n  Per-battery results (LOOCV):")
for i in range(len(all_entries)):
    mask = np.ones(len(all_entries), dtype=bool)
    mask[i] = False
    fv = ref_feat_B[i]
    est = idw_estimate(fv, best_weights, ref_soh_B[mask], ref_feat_B[mask])
    err = est - all_entries[i]["known_SOH"]
    print(f"    {all_entries[i]['label']:12s} known={all_entries[i]['known_SOH']:5.1f}% "
          f"est={est:5.1f}% err={err:+5.1f}%")


# Strategy C: R_DC + dV_dAh_norm only (no SOC, no delta_V_500, no V_ocv)
print("\n--- Strategy C: R_DC + dV_dAh_norm only (2 features, all refs) ---")
ref_feat_C = np.array([
    [d["R_dc"], d["dV_dAh_norm"]]
    for d in all_entries
])

best_err_C = 999
best_weights_C = None
for w_rdc in [1.0, 2.0, 3.0, 4.0, 5.0]:
    for w_dvn in [0.5, 1.0, 2.0, 3.0, 4.0]:
        weights_test = np.array([w_rdc, w_dvn])
        total_err = 0
        for i in range(len(all_entries)):
            mask = np.ones(len(all_entries), dtype=bool)
            mask[i] = False
            fv = ref_feat_C[i]
            est = idw_estimate(fv, weights_test, ref_soh_B[mask], ref_feat_C[mask])
            total_err += (est - all_entries[i]["known_SOH"]) ** 2
        rmse = math.sqrt(total_err / len(all_entries))
        if rmse < best_err_C:
            best_err_C = rmse
            best_weights_C = weights_test.copy()

print(f"  Best weights: R_dc={best_weights_C[0]}, dV_norm={best_weights_C[1]}")
print(f"  Best LOOCV RMSE: {best_err_C:.2f}%")

print(f"\n  Per-battery results (LOOCV):")
for i in range(len(all_entries)):
    mask = np.ones(len(all_entries), dtype=bool)
    mask[i] = False
    fv = ref_feat_C[i]
    est = idw_estimate(fv, best_weights_C, ref_soh_B[mask], ref_feat_C[mask])
    err = est - all_entries[i]["known_SOH"]
    print(f"    {all_entries[i]['label']:12s} known={all_entries[i]['known_SOH']:5.1f}% "
          f"est={est:5.1f}% err={err:+5.1f}%")


# Strategy D: Include delta_V_500 but with SOC dimension
print("\n--- Strategy D: R_DC + dV_norm + SOC + delta_V_500 (4 features, all refs) ---")
ref_feat_D = np.array([
    [d["R_dc"], d["dV_dAh_norm"], d["SOC%"], d["delta_V_500"] or 0]
    for d in all_entries
])

best_err_D = 999
best_weights_D = None
for w_rdc in [2.0, 3.0, 4.0, 5.0]:
    for w_dvn in [1.0, 2.0, 3.0]:
        for w_soc in [2.0, 3.0, 4.0, 5.0]:
            for w_dv5 in [0.0, 0.5, 1.0, 2.0]:
                weights_test = np.array([w_rdc, w_dvn, w_soc, w_dv5])
                total_err = 0
                for i in range(len(all_entries)):
                    mask = np.ones(len(all_entries), dtype=bool)
                    mask[i] = False
                    fv = ref_feat_D[i]
                    est = idw_estimate(fv, weights_test, ref_soh_B[mask], ref_feat_D[mask])
                    total_err += (est - all_entries[i]["known_SOH"]) ** 2
                rmse = math.sqrt(total_err / len(all_entries))
                if rmse < best_err_D:
                    best_err_D = rmse
                    best_weights_D = weights_test.copy()

print(f"  Best weights: R_dc={best_weights_D[0]}, dV_norm={best_weights_D[1]}, SOC={best_weights_D[2]}, dV500={best_weights_D[3]}")
print(f"  Best LOOCV RMSE: {best_err_D:.2f}%")

print(f"\n  Per-battery results (LOOCV):")
for i in range(len(all_entries)):
    mask = np.ones(len(all_entries), dtype=bool)
    mask[i] = False
    fv = ref_feat_D[i]
    est = idw_estimate(fv, best_weights_D, ref_soh_B[mask], ref_feat_D[mask])
    err = est - all_entries[i]["known_SOH"]
    print(f"    {all_entries[i]['label']:12s} known={all_entries[i]['known_SOH']:5.1f}% "
          f"est={est:5.1f}% err={err:+5.1f}%")


print("\n" + "=" * 70)
print("STEP 4: Generate config.py REFERENCE_TABLE for best strategy")
print("=" * 70)

# Print the new reference table entries
print("\nREFERENCE_TABLE = [")
print("    # (SOH%,  SOC_start%,  R_dc,  dV_dAh_norm,  delta_V_500_mV)")
for d in sorted(all_data, key=lambda x: -x["known_SOH"]):
    dv500 = d["delta_V_500"] if d["delta_V_500"] is not None else 0.0
    print(f"    ({d['known_SOH']:5.1f}, {d['SOC%']:5.1f}, {d['R_dc']:6.1f}, {d['dV_dAh_norm']:.4f}, {dv500:6.1f}),  # {d['label']}")
print("]")
