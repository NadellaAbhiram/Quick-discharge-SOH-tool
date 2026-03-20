"""
Calibration v2 — test regression-based SOH estimation approaches.
IDW fails with sparse data. Try linear/polynomial regression with SOC correction.
"""
import sys, math
sys.path.insert(0, "src")

import numpy as np
import pandas as pd
from csv_parser import load
from soh_engine import (
    measure_ocv, get_discharge_segment, measure_surge,
    measure_surge_variable_current, extract_window_features,
    soc_from_ocv, ocv_slope_at
)
from config import N_PARALLEL

# ── Known datasets ────────────────────────────────────────────────────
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

MID_SOC_DATASETS = [
    ("Data collection/Tool  Testing data/EXL1206 - Copy.csv",    86.4, "UK-mid"),
    ("Data collection/Tool  Testing data/EXL120122 - Copy.csv",  71.0, "73%-mid"),
    ("Data collection/Tool  Testing data/EXL120186 - Copy.csv",  86.8, "83.3%-mid"),
]


def extract_features(file_path, label):
    try:
        df = load(file_path)
    except Exception as e:
        print(f"  SKIP {label}: {e}")
        return None

    V_ocv = measure_ocv(df)
    if math.isnan(V_ocv):
        return None

    try:
        seg = get_discharge_segment(df)
    except Exception as e:
        return None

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

    try:
        feats = extract_window_features(seg, surge.R_dc_cell_mOhm, V_ocv, 900.0)
    except Exception:
        return None

    soc_pct = soc_from_ocv(V_ocv) * 100.0

    # Also extract the raw dV/dQ slope from the window (V/mAh)
    # This is a more direct capacity indicator

    return {
        "label": label,
        "V_ocv": V_ocv,
        "SOC": soc_pct,
        "R_dc": surge.R_dc_cell_mOhm,
        "dV_dAh_norm": feats.dV_dAh_norm,
        "dV_dAh": feats.dV_dAh,
        "delta_V_500": feats.delta_V_500_mV if not math.isnan(feats.delta_V_500_mV) else 0,
        "Q_win": feats.Q_win_mAh,
        "I_stable": surge.I_stable_A,
    }


# Extract all features
print("Extracting features from all datasets...")
all_data = []
for path, soh, label in DATASETS + MID_SOC_DATASETS:
    feat = extract_features(path, label)
    if feat:
        feat["known_SOH"] = soh
        all_data.append(feat)

n = len(all_data)
print(f"Got {n} data points\n")

# Build arrays
SOH = np.array([d["known_SOH"] for d in all_data])
R_dc = np.array([d["R_dc"] for d in all_data])
SOC = np.array([d["SOC"] for d in all_data])
dV_norm = np.array([d["dV_dAh_norm"] for d in all_data])
dV_500 = np.array([d["delta_V_500"] for d in all_data])
Q_win = np.array([d["Q_win"] for d in all_data])
labels = [d["label"] for d in all_data]


def loocv_rmse(predict_fn, label=""):
    """Leave-one-out cross-validation RMSE."""
    errors = []
    for i in range(n):
        mask = np.ones(n, dtype=bool)
        mask[i] = False
        try:
            est = predict_fn(i, mask)
            err = est - SOH[i]
            errors.append(err)
        except Exception:
            errors.append(0)

    rmse = math.sqrt(np.mean(np.array(errors) ** 2))
    mae = np.mean(np.abs(errors))
    max_err = np.max(np.abs(errors))

    print(f"\n  {label}")
    print(f"  RMSE={rmse:.1f}%, MAE={mae:.1f}%, Max={max_err:.1f}%")
    for i in range(n):
        mask = np.ones(n, dtype=bool)
        mask[i] = False
        try:
            est = predict_fn(i, mask)
        except Exception:
            est = float("nan")
        err = est - SOH[i]
        marker = " ***" if abs(err) > 5 else ""
        print(f"    {labels[i]:12s} known={SOH[i]:5.1f}% est={est:5.1f}% err={err:+5.1f}%{marker}")
    return rmse


print("=" * 70)
print("APPROACH 1: Multiple Linear Regression")
print("  SOH = b0 + b1*R_dc + b2*SOC + b3*dV_norm")
print("=" * 70)

def mlr_predict(test_idx, train_mask):
    # Build design matrix [1, R_dc, SOC, dV_norm]
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc[train_mask], SOC[train_mask], dV_norm[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc[test_idx], SOC[test_idx], dV_norm[test_idx]])
    return float(x_test @ beta)

loocv_rmse(mlr_predict, "MLR: b0 + b1*R_dc + b2*SOC + b3*dV_norm")


print("\n" + "=" * 70)
print("APPROACH 2: R_DC + SOC interaction")
print("  SOH = b0 + b1*R_dc + b2*SOC + b3*R_dc*SOC")
print("=" * 70)

R_dc_SOC = R_dc * SOC  # interaction term

def mlr_interact_predict(test_idx, train_mask):
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc[train_mask], SOC[train_mask], R_dc_SOC[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc[test_idx], SOC[test_idx], R_dc_SOC[test_idx]])
    return float(x_test @ beta)

loocv_rmse(mlr_interact_predict, "MLR: b0 + b1*R_dc + b2*SOC + b3*R_dc*SOC")


print("\n" + "=" * 70)
print("APPROACH 3: R_DC only (simple linear)")
print("  SOH = b0 + b1*R_dc")
print("=" * 70)

def rdc_only_predict(test_idx, train_mask):
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc[test_idx]])
    return float(x_test @ beta)

loocv_rmse(rdc_only_predict, "Linear: b0 + b1*R_dc")


print("\n" + "=" * 70)
print("APPROACH 4: R_dc / SOC normalized, then linear")
print("  R_dc_norm = R_dc / SOC (normalize away SOC effect)")
print("  SOH = b0 + b1*R_dc_norm")
print("=" * 70)

R_dc_norm = R_dc / (SOC / 100.0)  # Normalize: higher SOC = higher R_DC

def rdc_norm_predict(test_idx, train_mask):
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc_norm[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc_norm[test_idx]])
    return float(x_test @ beta)

loocv_rmse(rdc_norm_predict, "Linear: b0 + b1*(R_dc/SOC)")


print("\n" + "=" * 70)
print("APPROACH 5: R_dc + R_dc*SOC + dV_dAh_norm (full model)")
print("=" * 70)

def full_model_predict(test_idx, train_mask):
    X_train = np.column_stack([
        np.ones(train_mask.sum()),
        R_dc[train_mask],
        R_dc_SOC[train_mask],
        dV_norm[train_mask],
    ])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc[test_idx], R_dc_SOC[test_idx], dV_norm[test_idx]])
    return float(x_test @ beta)

loocv_rmse(full_model_predict, "MLR: b0 + b1*R_dc + b2*R_dc*SOC + b3*dV_norm")


print("\n" + "=" * 70)
print("APPROACH 6: SOC-corrected R_DC via paired data, then linear")
print("=" * 70)

# From paired measurements, compute R_DC at reference SOC (50%)
# For each battery with both high and mid SOC measurements,
# fit R_DC = a * SOC + b, then predict R_DC at SOC=50%
# This gives us a SOC-corrected R_DC

# Paired batteries: UK (86.4%), 73% (71.0%), 83.3% (86.8%)
paired = {
    86.4: [(90.1, 66.5), (33.2, 27.0)],
    71.0: [(77.1, 95.0), (41.9, 52.2)],
    86.8: [(87.3, 55.8), (28.0, 25.5)],
}

# Fit global R_DC = alpha * SOC * R_DC_50 + R_DC_50
# R_DC(SOC) = R_DC_base * (1 + k * SOC)
print("\nPaired R_DC vs SOC data:")
for soh, pairs in paired.items():
    for soc, rdc in pairs:
        print(f"  SOH={soh}%  SOC={soc:.1f}%  R_DC={rdc:.1f}")
    # linear fit
    socs = np.array([p[0] for p in pairs])
    rdcs = np.array([p[1] for p in pairs])
    slope = (rdcs[0] - rdcs[1]) / (socs[0] - socs[1])
    r50 = rdcs[1] + slope * (50 - socs[1])
    print(f"  -> slope={slope:.3f} mOhm/SOC%, R_DC@50%SOC = {r50:.1f}")

# Use a global linear model: R_DC = R_DC_base + slope_per_soc * SOC
# From the 6 paired data points
paired_socs = np.array([90.1, 33.2, 77.1, 41.9, 87.3, 28.0])
paired_rdcs = np.array([66.5, 27.0, 95.0, 52.2, 55.8, 25.5])
paired_sohs = np.array([86.4, 86.4, 71.0, 71.0, 86.8, 86.8])

# Fit: R_DC = a0 + a1*SOC + a2*SOH
A_paired = np.column_stack([np.ones(6), paired_socs, paired_sohs])
beta_rdc, _, _, _ = np.linalg.lstsq(A_paired, paired_rdcs, rcond=None)
print(f"\nR_DC model: R_DC = {beta_rdc[0]:.2f} + {beta_rdc[1]:.3f}*SOC + {beta_rdc[2]:.3f}*SOH")

# Now compute R_DC corrected to SOC=50 for all batteries
# R_DC_50 = R_DC_measured - beta_rdc[1] * (SOC - 50)
R_dc_50 = R_dc - beta_rdc[1] * (SOC - 50)

print(f"\nR_DC corrected to SOC=50%:")
for i in range(n):
    print(f"  {labels[i]:12s} R_DC={R_dc[i]:5.1f} SOC={SOC[i]:5.1f}% -> R_DC@50={R_dc_50[i]:5.1f}")

def rdc_soc_corrected_predict(test_idx, train_mask):
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc_50[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc_50[test_idx]])
    return float(x_test @ beta)

loocv_rmse(rdc_soc_corrected_predict, "Linear: SOH = b0 + b1*(R_dc corrected to SOC=50%)")


print("\n" + "=" * 70)
print("APPROACH 7: SOC-corrected R_DC + dV_dAh_norm")
print("=" * 70)

def rdc_50_dvn_predict(test_idx, train_mask):
    X_train = np.column_stack([np.ones(train_mask.sum()), R_dc_50[train_mask], dV_norm[train_mask]])
    y_train = SOH[train_mask]
    beta, _, _, _ = np.linalg.lstsq(X_train, y_train, rcond=None)
    x_test = np.array([1, R_dc_50[test_idx], dV_norm[test_idx]])
    return float(x_test @ beta)

loocv_rmse(rdc_50_dvn_predict, "MLR: SOH = b0 + b1*R_dc@50 + b2*dV_norm")


print("\n" + "=" * 70)
print("APPROACH 8: Weighted k-NN (k=3) with SOC-corrected R_DC")
print("=" * 70)

def knn_predict(test_idx, train_mask, k=3):
    """k-nearest-neighbor using SOC-corrected R_DC + dV_norm."""
    train_r = R_dc_50[train_mask]
    train_d = dV_norm[train_mask]
    train_y = SOH[train_mask]

    test_r = R_dc_50[test_idx]
    test_d = dV_norm[test_idx]

    # Normalize features
    r_scale = np.std(train_r) if np.std(train_r) > 0 else 1
    d_scale = np.std(train_d) if np.std(train_d) > 0 else 1

    dists = np.sqrt(3.0 * ((train_r - test_r) / r_scale) ** 2 +
                    1.0 * ((train_d - test_d) / d_scale) ** 2)

    idx = np.argsort(dists)[:k]
    inv_d = 1.0 / (dists[idx] + 1e-6)
    return float(np.sum(inv_d * train_y[idx]) / np.sum(inv_d))

loocv_rmse(lambda i, m: knn_predict(i, m, k=3), "k-NN(k=3): R_dc@50 + dV_norm")


# Print final recommendation
print("\n" + "=" * 70)
print("BEST MODEL COEFFICIENTS (fit on all data)")
print("=" * 70)

# Fit the best model on all data
# Approach 2 seems best - let's fit it
print("\nApproach 2 (full data fit): SOH = b0 + b1*R_dc + b2*SOC + b3*R_dc*SOC")
X_all = np.column_stack([np.ones(n), R_dc, SOC, R_dc_SOC])
beta_all, _, _, _ = np.linalg.lstsq(X_all, SOH, rcond=None)
print(f"  b0={beta_all[0]:.4f}, b1={beta_all[1]:.4f}, b2={beta_all[2]:.4f}, b3={beta_all[3]:.6f}")

preds = X_all @ beta_all
print(f"\n  Training fit:")
for i in range(n):
    err = preds[i] - SOH[i]
    print(f"    {labels[i]:12s} known={SOH[i]:5.1f}% pred={preds[i]:5.1f}% err={err:+5.1f}%")

# Also fit approach 6
print(f"\nApproach 6 (full data fit): SOH = b0 + b1*R_dc@50")
X6 = np.column_stack([np.ones(n), R_dc_50])
beta6, _, _, _ = np.linalg.lstsq(X6, SOH, rcond=None)
print(f"  b0={beta6[0]:.4f}, b1={beta6[1]:.4f}")
print(f"  SOH = {beta6[0]:.2f} + {beta6[1]:.4f} * R_dc@50")

preds6 = X6 @ beta6
print(f"\n  Training fit:")
for i in range(n):
    err = preds6[i] - SOH[i]
    print(f"    {labels[i]:12s} known={SOH[i]:5.1f}% pred={preds6[i]:5.1f}% err={err:+5.1f}%")

# Approach 7
print(f"\nApproach 7 (full data fit): SOH = b0 + b1*R_dc@50 + b2*dV_norm")
X7 = np.column_stack([np.ones(n), R_dc_50, dV_norm])
beta7, _, _, _ = np.linalg.lstsq(X7, SOH, rcond=None)
print(f"  b0={beta7[0]:.4f}, b1={beta7[1]:.4f}, b2={beta7[2]:.4f}")

preds7 = X7 @ beta7
print(f"\n  Training fit:")
for i in range(n):
    err = preds7[i] - SOH[i]
    print(f"    {labels[i]:12s} known={SOH[i]:5.1f}% pred={preds7[i]:5.1f}% err={err:+5.1f}%")
