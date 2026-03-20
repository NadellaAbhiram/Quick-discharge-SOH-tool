"""
config.py — Pack specifications, constants, and Azure settings for Battery SOH Estimator.

P42A 6s3p configuration with empirical reference table and IDW weights.
"""

# ─── Pack Specification ────────────────────────────────────────────────────

PACK_NAME = "Molicel P42A 6s3p"
DESIGN_CAP_mAh = 12600  # 6s × 3p × 4,200 mAh/cell (nominal)
N_SERIES = 6
N_PARALLEL = 3
NOMINAL_CELL_V = 3.6
CHARGE_CUTOFF_V_CELL = 4.2
DISCHARGE_CUTOFF_V_CELL = 2.5
CUTOFF_V_CELL = DISCHARGE_CUTOFF_V_CELL  # 2.5 V/cell minimum

# Cell voltage columns in CSV (case-sensitive)
CELL_COLS = ["CellVolt1", "CellVolt2", "CellVolt3", "CellVolt4", "CellVolt5", "CellVolt6"]

# Optional ambient / cell temperature column.
# Add a column with this exact name to the BMS discharge log to enable
# temperature-aware R_dc normalisation (selects 5 / 25 / 40 °C table).
# Unit must be °C.  Column is optional — falls back to 25 °C if absent.
# Accepted aliases (first match wins, checked in this order):
TEMP_COL         = "AuxTemp"          # canonical name expected in Format-A logs
TEMP_COL_ALIASES = [                  # also accepted; csv_parser renames to TEMP_COL
    "AuxTemp",
    "Temp_C",
    "Temperature",
    "CellTemp",
    "Aux_Temperature",
]
TEMP_VALID_RANGE = (-20.0, 70.0)      # °C — readings outside this are ignored

# ─── Surge Measurement Parameters ──────────────────────────────────────────

SURGE_SKIP = 2      # Skip first 2 transient samples
SURGE_AVG = 5       # Average next 5 samples (indices 2-6)

# ─── P42A Datasheet Discharge Curves (per cell, V vs mAh) ─────────────────
# Digitised from Molicel INR21700-P42A-V3 datasheet discharge rate chart.
# Conditions: CC-CV charge 4.2A/4.2V/50mA, discharge cut-off 2.5V, 23°C.
# Format: (Q_discharged_mAh, V_cell) — ascending Q order.
# Total capacity at each rate (endpoint at 2.5V):
#   0.84A → ~4200 mAh    4.2A → ~4150 mAh
#   10A   → ~4100 mAh   20A  → ~4050 mAh   30A → ~3900 mAh

P42A_DISCHARGE_0_84A = [
    (0,    4.170), (200,  4.150), (400,  4.120), (600,  4.100),
    (800,  4.080), (1000, 4.050), (1200, 4.025), (1400, 3.995),
    (1600, 3.970), (1800, 3.940), (2000, 3.910), (2200, 3.885),
    (2400, 3.860), (2600, 3.835), (2800, 3.810), (3000, 3.775),
    (3200, 3.730), (3400, 3.665), (3600, 3.570), (3700, 3.475),
    (3800, 3.365), (3900, 3.215), (4000, 3.040), (4100, 2.780),
    (4200, 2.500),
]

P42A_DISCHARGE_4_2A = [
    (0,    4.100), (400,  4.060), (800,  4.020), (1200, 3.970),
    (1600, 3.925), (2000, 3.870), (2400, 3.820), (2800, 3.775),
    (3200, 3.715), (3600, 3.560), (3800, 3.420), (3900, 3.215),
    (4000, 2.980), (4100, 2.680), (4150, 2.500),
]

P42A_DISCHARGE_10A = [
    (0,    3.990), (400,  3.970), (800,  3.930), (1200, 3.880),
    (1600, 3.840), (2000, 3.790), (2400, 3.740), (2800, 3.695),
    (3200, 3.635), (3600, 3.490), (3700, 3.370), (3800, 3.210),
    (3900, 2.990), (4000, 2.740), (4100, 2.500),
]

P42A_DISCHARGE_20A = [
    (0,    3.760), (400,  3.735), (800,  3.695), (1200, 3.650),
    (1600, 3.610), (2000, 3.570), (2400, 3.520), (2800, 3.480),
    (3200, 3.415), (3600, 3.270), (3700, 3.140), (3800, 2.990),
    (3900, 2.790), (4000, 2.555), (4050, 2.500),
]

P42A_DISCHARGE_30A = [
    (0,    3.620), (400,  3.600), (800,  3.565), (1200, 3.525),
    (1600, 3.490), (2000, 3.450), (2400, 3.400), (2800, 3.365),
    (3200, 3.295), (3600, 3.145), (3700, 2.990), (3800, 2.790),
    (3850, 2.650), (3900, 2.500),
]

# All discharge curves keyed by current (A) for rate-lookup
P42A_DISCHARGE_CURVES = {
    0.84: P42A_DISCHARGE_0_84A,
    4.2:  P42A_DISCHARGE_4_2A,
    10.0: P42A_DISCHARGE_10A,
    20.0: P42A_DISCHARGE_20A,
    30.0: P42A_DISCHARGE_30A,
}

# ─── P42A OCV-SOC Lookup Table (per cell, V) ──────────────────────────────
# Derived from 0.84A (0.2C) discharge curve + 15 mV IR correction
# (R_dc_new ≈ 18 mΩ, I=0.84A → V_drop = 15 mV added back to get OCV).
# Cross-checked against Molicel P42A characterisation data.
# Format: (OCV_V, SOC_fraction) — descending OCV order.

P42A_OCV_SOC = [
    (4.200, 1.000), (4.168, 0.952), (4.140, 0.905), (4.115, 0.857),
    (4.095, 0.810), (4.068, 0.762), (4.042, 0.714), (4.012, 0.667),
    (3.985, 0.619), (3.957, 0.571), (3.928, 0.524), (3.900, 0.476),
    (3.875, 0.429), (3.850, 0.381), (3.828, 0.333), (3.793, 0.286),
    (3.748, 0.238), (3.683, 0.190), (3.588, 0.143), (3.493, 0.095),
    (3.383, 0.071), (3.233, 0.048), (3.058, 0.024),
    # Steep tail — P42A drops sharply below 3.0 V
    (2.800, 0.010),
    (2.600, 0.003),
    (2.500, 0.000),
]

# ─── P42A R_dc SOC Normalisation Table ────────────────────────────────────
# Source: Stanford University / OSF dataset (osf.io/9ceav)
#   "High-power lithium-ion battery characterization dataset for
#    stochastic battery modeling"
#   Phase-2 HCGT (High-Current Galvanostatic Test) pulse experiments.
#   12 fresh P42A cells × 3 temperatures (5/25/40°C) × ~39 SOC×current
#   combinations = 468 measurements per temperature (1 404 total).
#   Extraction script: hcgt_rdc_analysis.py (see SOH Tool root).
#   R_dc computed from voltage step at each discharge-pulse onset:
#     R_dc = (V_OCV_pre_pulse - V_pulse_first_sample) / |I_pulse|
#   (Arbin's built-in "Internal Resistance(Ohm)" column was entirely NaN.)
#
# Reference SOC: 50%.  Factor definition:
#   factor(SOC, T) = R_dc_fresh(50 % SOC, T) / R_dc_fresh(SOC, T)
#   R_dc_norm      = R_dc_measured * factor(SOC_measured, T)
#
# Applying the factor converts any measurement to its 50%-SOC equivalent so
# the GPR sees a feature that is independent of starting SOC.
#
# SOC-dependence shape is assumed constant across ageing — supported by
# electrochemical theory (SEI/lithium-plating resistance scales uniformly
# while retaining the same SOC-kinetics profile).
#
# Verified reference R_dc at 50% SOC (mean over SOC 44-56% window, N~70/temp):
#   5 C  ->  19.37 mOhm  (reference for 5 C factors below)
#   25 C ->  13.51 mOhm  (reference for 25 C factors below)
#   40 C ->  11.29 mOhm  (reference for 40 C factors below)
#
# Format per temperature key: [(SOC_pct, factor), ...] — ascending SOC order.

P42A_RDC_SOC_NORM: dict[int, list[tuple[float, float]]] = {
    # ── 5°C — cold operation ──────────────────────────────────────────────
    # Note: ≥90% SOC shows a large R_dc peak at 5°C (SEI kinetics slow when
    # cold + fully lithiated); factor 0.825 at SOC=95% is from N=130 pulses
    # in 90-100% bins and is physically expected.
    # SOC=14% factor CORRECTED from previous 1.005 (incorrect) to 0.970
    # based on direct measurement from 33 pulses at 12-20% SOC at 5°C.
    5: [
        ( 2,  0.909),  # N=37,  R_dc=21.31 mOhm
        (14,  0.970),  # N=33,  R_dc=19.98 mOhm  (corrected — was 1.005)
        (30,  0.987),  # N=64,  R_dc=19.63 mOhm
        (46,  0.996),  # interpolated between 30% and 62%
        (50,  1.000),  # reference — 19.37 mOhm at 50% SOC
        (62,  0.994),  # N=71,  R_dc=19.49 mOhm  (corrected — was 1.005)
        (78,  0.974),  # N=67,  R_dc=19.89 mOhm
        (95,  0.825),  # N=130, R_dc=23.50 mOhm  (large SEI peak at cold+full)
    ],
    # ── 25°C — nominal operation ──────────────────────────────────────────
    25: [
        ( 2,  0.912),  # N=60,  R_dc=14.89 mOhm
        (14,  0.965),  # N=48,  R_dc=14.08 mOhm
        (30,  0.995),  # N=72,  R_dc=13.65 mOhm
        (46,  1.000),  # interpolated — near-flat plateau
        (50,  1.000),  # reference — 13.51 mOhm at 50% SOC
        (62,  0.997),  # N=72,  R_dc=13.62 mOhm
        (78,  0.983),  # N=72,  R_dc=13.82 mOhm
        (95,  0.921),  # N=72,  R_dc=14.75 mOhm
    ],
    # ── 40°C — hot operation ──────────────────────────────────────────────
    40: [
        ( 2,  0.938),  # N=60,  R_dc=12.04 mOhm
        (14,  0.976),  # N=48,  R_dc=11.58 mOhm
        (30,  0.994),  # N=72,  R_dc=11.36 mOhm
        (46,  1.000),  # interpolated — near-flat plateau
        (50,  1.000),  # reference — 11.29 mOhm at 50% SOC
        (62,  0.997),  # N=72,  R_dc=11.33 mOhm
        (78,  0.986),  # N=72,  R_dc=11.45 mOhm
        (95,  0.940),  # N=72,  R_dc=12.02 mOhm
    ],
}

# ─── GPR Training Data ───────────────────────────────────────────────────
# 8 real P42A 6s3p full-discharge tests (Coulomb counting, 2.5 V/cell cutoff).
#
# R_dc_norm: each raw R_dc corrected to its 50 %-SOC equivalent using the
#   P42A_RDC_SOC_NORM table at 25°C (training packs were measured at room T).
#   This removes the SOC bias so the GPR feature tracks SOH only.
#
# How R_dc_norm was computed for each training point (25°C table):
#   SOC 77.1 % → factor 0.978  →  95.0 × 0.978 = 92.9 mΩ
#   SOC 87.4 % → factor 0.942  →  54.0 × 0.942 = 50.9 mΩ
#   SOC 85.9 % → factor 0.947  →  48.0 × 0.947 = 45.5 mΩ
#   SOC 87.3 % → factor 0.942  →  55.8 × 0.942 = 52.6 mΩ
#   SOC 89.7 % → factor 0.933  →  61.9 × 0.933 = 57.8 mΩ
#   SOC 85.4 % → factor 0.949  →  85.5 × 0.949 = 81.1 mΩ
#   SOC 97.1 % → factor 0.905* →  30.2 × 0.905 = 27.3 mΩ   (* extrapolated)
#   SOC 90.1 % → factor 0.931  →  66.5 × 0.931 = 61.9 mΩ

GPR_TRAINING_DATA = [
    # R_dc(mΩ)  SOC(%)  SOH(%)   R_dc_norm(mΩ) — feature used by GPR
    {"R_dc": 95.0, "SOC": 77.1, "SOH": 71.0, "R_dc_norm": 92.9},
    {"R_dc": 54.0, "SOC": 87.4, "SOH": 81.5, "R_dc_norm": 50.9},
    {"R_dc": 48.0, "SOC": 85.9, "SOH": 78.1, "R_dc_norm": 45.5},
    {"R_dc": 55.8, "SOC": 87.3, "SOH": 86.8, "R_dc_norm": 52.6},
    {"R_dc": 61.9, "SOC": 89.7, "SOH": 87.5, "R_dc_norm": 57.8},
    {"R_dc": 85.5, "SOC": 85.4, "SOH": 79.0, "R_dc_norm": 81.1},
    {"R_dc": 30.2, "SOC": 97.1, "SOH": 91.7, "R_dc_norm": 27.3},
    {"R_dc": 66.5, "SOC": 90.1, "SOH": 86.4, "R_dc_norm": 61.9},
]

# MLR approach 2 coefficients: SOH = B0 + B1*R_dc + B2*SOC + B3*(R_dc*SOC)
# Fitted on all 8 full-discharge datasets; LOOCV RMSE = 4.2 %
# (calibrate2.py — approach 2 full-data fit)
SOH_REGRESSION_COEFFS = {
    "B0": 112.09,
    "B1": -1.007,
    "B2": -0.219,
    "B3":  0.00971,
}

# Training data range — used for out-of-range warnings
# R_dc_norm range reflects the SOC-corrected feature space used by the GPR.
SOH_TRAIN_RANGE = {
    "R_dc":      (30.2,  95.0),   # raw measured R_dc (informational)
    "R_dc_norm": (27.3,  92.9),   # SOC-normalised R_dc — GPR feature range
    "SOC":       (77.1,  97.1),
    "SOH":       (71.0,  91.7),
}

# ─── Azure / OneDrive Configuration ────────────────────────────────────────

# Default Azure app client ID (users can override with their own in settings)
DEFAULT_AZURE_CLIENT_ID = "YOUR_AZURE_CLIENT_ID_HERE"

# Authority for MSAL
AZURE_AUTHORITY = "https://login.microsoftonline.com/common"

# Scopes required for Graph API
GRAPH_SCOPES = ["Files.ReadWrite"]

# Graph API base URL
GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"

# Default OneDrive folder for uploads
DEFAULT_ONEDRIVE_FOLDER = "BatterySOH"

# ─── Application Settings ──────────────────────────────────────────────────

APP_NAME = "Battery SOH Estimator"
APP_VERSION = "1.0.0"
CONFIG_DIR = "~/.battery_soh"
CONFIG_FILE = "config.json"

# Window parameters
GUI_WIDTH = 900
GUI_HEIGHT = 650
THEME = "dark"  # "dark" or "light"

# Default short-window duration for partial discharge analysis
DEFAULT_WINDOW_SECONDS = 900  # 15 minutes

# ─── IDW Sliding-Window Training Data ──────────────────────────────────────
#
# Precomputed by calibrate3.py from 8 full-discharge logs.
# Each entry is a dict with keys:
#   known_soh            : Coulomb-counted SOH for this battery (%)
#   soc_start_pct        : starting SOC of the 15-min window (%)
#   dV_dAh_norm          : normalised voltage drop per mAh (mV/mAh / OCV_slope)
#   cell_spread_start_mV : max-min cell voltage at window start (mV)
#   cell_spread_delta_mV : cell spread change over window (mV, + = diverging)
#   weakest_cell_drop_mV : voltage drop of weakest cell over window (mV)
#   R_dc_cell_mOhm       : DC resistance at discharge start (mOhm/cell)
#
# Leave empty until calibrate3.py has been run. The tool will fall back
# to GPR while this list is empty.
IDW_TRAINING_WINDOWS: list = [
    # generated by calibrate3.py
    {'known_soh': 91.7, 'soc_start_pct': 94.9, 'dV_dAh_norm': 0.11463, 'cell_spread_start_mV': 39.0, 'cell_spread_delta_mV': -5.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 89.9, 'dV_dAh_norm': 0.10119, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -3.0, 'weakest_cell_drop_mV': 76.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 84.8, 'dV_dAh_norm': 0.09920, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 62.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 80.0, 'dV_dAh_norm': 0.07185, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 61.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 75.0, 'dV_dAh_norm': 0.13503, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 5.0, 'weakest_cell_drop_mV': 111.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 70.0, 'dV_dAh_norm': 0.13884, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 131.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.14933, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 123.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 59.9, 'dV_dAh_norm': 0.13102, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 112.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 54.8, 'dV_dAh_norm': 0.11145, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 50.0, 'dV_dAh_norm': 0.11070, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 95.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 44.9, 'dV_dAh_norm': 0.12292, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 39.9, 'dV_dAh_norm': 0.13527, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 104.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.16404, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 112.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 91.7, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.10521, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 114.0, 'R_dc_cell_mOhm': 30.2},  # NEW
    {'known_soh': 87.5, 'soc_start_pct': 77.3, 'dV_dAh_norm': 0.10820, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 91.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 77.3, 'dV_dAh_norm': 0.10820, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 91.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 77.3, 'dV_dAh_norm': 0.10820, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 91.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 77.3, 'dV_dAh_norm': 0.10820, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 91.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 75.0, 'dV_dAh_norm': 0.12525, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 100.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 70.0, 'dV_dAh_norm': 0.10202, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 64.8, 'dV_dAh_norm': 0.10519, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 88.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 60.0, 'dV_dAh_norm': 0.09597, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 83.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 55.0, 'dV_dAh_norm': 0.09532, 'cell_spread_start_mV': 30.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 87.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 50.0, 'dV_dAh_norm': 0.11585, 'cell_spread_start_mV': 30.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 100.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 45.0, 'dV_dAh_norm': 0.13966, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 111.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 39.9, 'dV_dAh_norm': 0.14867, 'cell_spread_start_mV': 30.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 114.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.17337, 'cell_spread_start_mV': 31.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 117.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 87.5, 'soc_start_pct': 29.9, 'dV_dAh_norm': 0.10701, 'cell_spread_start_mV': 30.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 119.0, 'R_dc_cell_mOhm': 61.9},  # 88.8%
    {'known_soh': 86.8, 'soc_start_pct': 91.2, 'dV_dAh_norm': 0.09362, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 83.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 89.7, 'dV_dAh_norm': 0.10214, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 80.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 85.0, 'dV_dAh_norm': 0.10494, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 67.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 80.0, 'dV_dAh_norm': 0.08446, 'cell_spread_start_mV': 32.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 73.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 75.0, 'dV_dAh_norm': 0.12376, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 100.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 69.9, 'dV_dAh_norm': 0.10721, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 100.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 65.0, 'dV_dAh_norm': 0.11193, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 92.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 59.9, 'dV_dAh_norm': 0.10141, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': -4.0, 'weakest_cell_drop_mV': 84.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 55.0, 'dV_dAh_norm': 0.09368, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 85.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 50.0, 'dV_dAh_norm': 0.11242, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 44.9, 'dV_dAh_norm': 0.14002, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 110.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 39.9, 'dV_dAh_norm': 0.15277, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 117.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 35.0, 'dV_dAh_norm': 0.17983, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 122.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.8, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.11176, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 122.0, 'R_dc_cell_mOhm': 55.8},  # 83.3%
    {'known_soh': 86.4, 'soc_start_pct': 93.0, 'dV_dAh_norm': 0.09613, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': -3.0, 'weakest_cell_drop_mV': 81.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 89.9, 'dV_dAh_norm': 0.10372, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 78.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 85.0, 'dV_dAh_norm': 0.11872, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 74.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 79.9, 'dV_dAh_norm': 0.11106, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 93.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 75.0, 'dV_dAh_norm': 0.12253, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 98.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 70.0, 'dV_dAh_norm': 0.09908, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 93.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.10274, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 85.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 59.9, 'dV_dAh_norm': 0.09533, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 83.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 55.0, 'dV_dAh_norm': 0.09804, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 90.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 49.9, 'dV_dAh_norm': 0.11998, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 104.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 44.9, 'dV_dAh_norm': 0.14337, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 112.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 40.0, 'dV_dAh_norm': 0.15302, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 117.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.17564, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 118.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 86.4, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.10702, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 118.0, 'R_dc_cell_mOhm': 66.5},  # UK
    {'known_soh': 81.5, 'soc_start_pct': 91.2, 'dV_dAh_norm': 0.11062, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': -3.0, 'weakest_cell_drop_mV': 95.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 89.7, 'dV_dAh_norm': 0.12226, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': -3.0, 'weakest_cell_drop_mV': 92.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 85.0, 'dV_dAh_norm': 0.13035, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 81.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 80.0, 'dV_dAh_norm': 0.10289, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 85.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 74.9, 'dV_dAh_norm': 0.13470, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 108.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 69.9, 'dV_dAh_norm': 0.11461, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 108.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.12076, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 60.0, 'dV_dAh_norm': 0.10941, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 95.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 55.0, 'dV_dAh_norm': 0.10496, 'cell_spread_start_mV': 32.0, 'cell_spread_delta_mV': 3.0, 'weakest_cell_drop_mV': 98.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 50.0, 'dV_dAh_norm': 0.11954, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 104.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 45.0, 'dV_dAh_norm': 0.14655, 'cell_spread_start_mV': 35.0, 'cell_spread_delta_mV': 3.0, 'weakest_cell_drop_mV': 117.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 40.0, 'dV_dAh_norm': 0.15918, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 3.0, 'weakest_cell_drop_mV': 124.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 35.0, 'dV_dAh_norm': 0.18560, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 127.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 81.5, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.11502, 'cell_spread_start_mV': 37.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 127.0, 'R_dc_cell_mOhm': 54.0},  # 75%
    {'known_soh': 79.1, 'soc_start_pct': 90.5, 'dV_dAh_norm': 0.08560, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 75.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 88.7, 'dV_dAh_norm': 0.09603, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 74.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 84.8, 'dV_dAh_norm': 0.10598, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 66.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 80.0, 'dV_dAh_norm': 0.09670, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 79.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 74.9, 'dV_dAh_norm': 0.11258, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 89.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 69.9, 'dV_dAh_norm': 0.09444, 'cell_spread_start_mV': 27.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 89.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.10403, 'cell_spread_start_mV': 29.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 85.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 60.0, 'dV_dAh_norm': 0.10548, 'cell_spread_start_mV': 30.0, 'cell_spread_delta_mV': -4.0, 'weakest_cell_drop_mV': 88.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 54.9, 'dV_dAh_norm': 0.11328, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 49.9, 'dV_dAh_norm': 0.13312, 'cell_spread_start_mV': 28.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 113.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 44.9, 'dV_dAh_norm': 0.15597, 'cell_spread_start_mV': 27.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 122.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 40.0, 'dV_dAh_norm': 0.16384, 'cell_spread_start_mV': 27.0, 'cell_spread_delta_mV': -1.0, 'weakest_cell_drop_mV': 126.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.18868, 'cell_spread_start_mV': 26.0, 'cell_spread_delta_mV': 1.0, 'weakest_cell_drop_mV': 128.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 79.1, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.11611, 'cell_spread_start_mV': 26.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 128.0, 'R_dc_cell_mOhm': 85.5},  # 79.1%
    {'known_soh': 78.1, 'soc_start_pct': 90.3, 'dV_dAh_norm': 0.12957, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 19.0, 'weakest_cell_drop_mV': 114.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 89.1, 'dV_dAh_norm': 0.12634, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 18.0, 'weakest_cell_drop_mV': 111.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 84.8, 'dV_dAh_norm': 0.13802, 'cell_spread_start_mV': 34.0, 'cell_spread_delta_mV': 14.0, 'weakest_cell_drop_mV': 96.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 80.0, 'dV_dAh_norm': 0.09964, 'cell_spread_start_mV': 31.0, 'cell_spread_delta_mV': 21.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 74.9, 'dV_dAh_norm': 0.12116, 'cell_spread_start_mV': 66.0, 'cell_spread_delta_mV': -7.0, 'weakest_cell_drop_mV': 90.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 69.9, 'dV_dAh_norm': 0.11446, 'cell_spread_start_mV': 54.0, 'cell_spread_delta_mV': 11.0, 'weakest_cell_drop_mV': 118.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.12483, 'cell_spread_start_mV': 58.0, 'cell_spread_delta_mV': 8.0, 'weakest_cell_drop_mV': 112.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 59.9, 'dV_dAh_norm': 0.11396, 'cell_spread_start_mV': 60.0, 'cell_spread_delta_mV': 3.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 54.9, 'dV_dAh_norm': 0.10444, 'cell_spread_start_mV': 52.0, 'cell_spread_delta_mV': 7.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 49.9, 'dV_dAh_norm': 0.11500, 'cell_spread_start_mV': 61.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 45.0, 'dV_dAh_norm': 0.13733, 'cell_spread_start_mV': 66.0, 'cell_spread_delta_mV': -11.0, 'weakest_cell_drop_mV': 97.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 39.9, 'dV_dAh_norm': 0.14520, 'cell_spread_start_mV': 58.0, 'cell_spread_delta_mV': -24.0, 'weakest_cell_drop_mV': 93.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.17415, 'cell_spread_start_mV': 61.0, 'cell_spread_delta_mV': -28.0, 'weakest_cell_drop_mV': 96.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 78.1, 'soc_start_pct': 30.0, 'dV_dAh_norm': 0.10978, 'cell_spread_start_mV': 58.0, 'cell_spread_delta_mV': -24.0, 'weakest_cell_drop_mV': 103.0, 'R_dc_cell_mOhm': 48.0},  # 77%
    {'known_soh': 71.0, 'soc_start_pct': 80.3, 'dV_dAh_norm': 0.12103, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 8.0, 'weakest_cell_drop_mV': 106.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 80.3, 'dV_dAh_norm': 0.12103, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 8.0, 'weakest_cell_drop_mV': 106.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 80.3, 'dV_dAh_norm': 0.12103, 'cell_spread_start_mV': 33.0, 'cell_spread_delta_mV': 8.0, 'weakest_cell_drop_mV': 106.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 79.4, 'dV_dAh_norm': 0.11894, 'cell_spread_start_mV': 32.0, 'cell_spread_delta_mV': 9.0, 'weakest_cell_drop_mV': 105.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 74.9, 'dV_dAh_norm': 0.12547, 'cell_spread_start_mV': 36.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 103.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 70.0, 'dV_dAh_norm': 0.10354, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 100.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 64.9, 'dV_dAh_norm': 0.11205, 'cell_spread_start_mV': 38.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 96.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 59.9, 'dV_dAh_norm': 0.10677, 'cell_spread_start_mV': 41.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 93.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 55.0, 'dV_dAh_norm': 0.10744, 'cell_spread_start_mV': 40.0, 'cell_spread_delta_mV': 5.0, 'weakest_cell_drop_mV': 101.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 50.0, 'dV_dAh_norm': 0.12516, 'cell_spread_start_mV': 41.0, 'cell_spread_delta_mV': 4.0, 'weakest_cell_drop_mV': 111.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 45.0, 'dV_dAh_norm': 0.14639, 'cell_spread_start_mV': 43.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 114.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 40.0, 'dV_dAh_norm': 0.15812, 'cell_spread_start_mV': 43.0, 'cell_spread_delta_mV': 2.0, 'weakest_cell_drop_mV': 123.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 34.9, 'dV_dAh_norm': 0.18232, 'cell_spread_start_mV': 44.0, 'cell_spread_delta_mV': -2.0, 'weakest_cell_drop_mV': 122.0, 'R_dc_cell_mOhm': 95.0},  # 73%
    {'known_soh': 71.0, 'soc_start_pct': 29.9, 'dV_dAh_norm': 0.11401, 'cell_spread_start_mV': 44.0, 'cell_spread_delta_mV': 0.0, 'weakest_cell_drop_mV': 125.0, 'R_dc_cell_mOhm': 95.0},  # 73%
]

# IDW feature weights — relative importance of each feature in distance calc.
# Tuned by LOOCV in calibrate3.py.
IDW_FEATURE_WEIGHTS: dict = {
    'dV_dAh_norm': 5.0,
    'soc_start_pct': 4.0,
    'cell_spread_start_mV': 0.0,
    'cell_spread_delta_mV': 0.5,
}
