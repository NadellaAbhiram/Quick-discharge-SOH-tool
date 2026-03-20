# Aereo Battery SOH Tool

Physics-based State of Health estimation from BQ40Z80 EVM logs.
No ML. No fuel gauge estimates. Raw ADC signals only.

---

## Pack Configuration

| Parameter        | Value                |
|------------------|----------------------|
| Cell model       | Molicel P42A         |
| Config           | 6S 3P                |
| Rated capacity   | 12,600 mAh           |
| Max voltage      | 25.2 V  (4.2V/cell)  |
| Nominal voltage  | 21.6 V  (3.6V/cell)  |
| Cutoff voltage   | 15.0 V  (2.5V/cell)  |

---

## Signals Used (ADC only)

| Column           | Signal         | Unit conversion       |
|------------------|----------------|-----------------------|
| `ElapsedTime`    | Time axis      | seconds               |
| `Voltage`        | Pack voltage   | mV ÷ 1000 → V         |
| `Current`        | Pack current   | mA ÷ 1000 → A         |
| `CellVolt1–6`    | Cell voltages  | mV ÷ 1000 → V         |

**Excluded (fuel gauge contaminated):** RemCap, FCC, RSOC, ASOC, SoH, CompRes, CycleCnt, Temperature.

---

## Analysis Engine

### 1. Segment Detection
Automatically detects charge and discharge segments from the current sign:
- Discharge: `I < −0.5 A` sustained for ≥ 30 seconds
- Charge: `I > +0.5 A`

### 2. Coulomb Counting (Capacity SOH)
Integrates discharge current over time:

```
Q = ∫ |I(t)| dt  [Ah]  → converted to mAh
SOH_cap = (Q_measured / 12600) × 100 %
```

Uses discharge side only — no balancing current contamination.

### 3. Rint Estimation (Resistance SOH)
Computed from the voltage step at discharge onset:

```
Rint = ΔV / ΔI  [mΩ]
SOH_rint = (Rint_baseline / Rint_measured) × 100 %
```

Requires a baseline battery to be set.

### 4. ICA (dQ/dV)
Incremental Capacity Analysis over the discharge segment:
- Builds cumulative Q(t) from coulomb counting
- Interpolates onto a uniform voltage grid
- Computes dQ/dV with Savitzky-Golay smoothing (window=51, polyorder=3)
- Plotted as a visual cross-check (not weighted in SOH formula)

### 5. SOH Fusion

```
SOH_final = SOH_cap × 0.65 + SOH_rint × 0.35
```

If Rint baseline is not set, SOH = SOH_cap only.

---

## SOH Condition Thresholds

| SOH %    | Condition  |
|----------|------------|
| ≥ 85 %   | GOOD       |
| 70–84 %  | FAIR       |
| 50–69 %  | DEGRADED   |
| < 50 %   | REPLACE    |

---

## Workflow

### First time — Calibration
1. Load the full charge/discharge log of your **best/newest battery**
2. Enter a battery ID (e.g. `BAT-001-REF`)
3. Click **★ Set as Baseline**
4. Optionally save to database

### Subsequent batteries
1. Load each battery's log CSV
2. Analysis runs automatically
3. SOH, capacity fade, Rint, cell balance all computed
4. Export PDF (field report) or HTML (lab dashboard)
5. Save to database for comparison

---

## Files

| File                | Purpose                                  |
|---------------------|------------------------------------------|
| `soh_tool.py`       | Main application                         |
| `requirements.txt`  | Python dependencies                      |
| `build_exe.bat`     | Builds standalone Windows `.exe`         |
| `baseline.json`     | Reference battery profile (auto-created) |
| `battery_db.json`   | Battery database (auto-created)          |

---

## Installation (Windows)

```
pip install -r requirements.txt
python soh_tool.py
```

## Build Standalone .exe (Windows)

```
build_exe.bat
```

Output: `dist\Aereo_SOH_Tool.exe` — no Python required on target machine.

---

## Notes

- The tool stores `baseline.json` and `battery_db.json` in the same directory as `soh_tool.py` (or next to the `.exe` after compilation).
- When running the compiled `.exe`, place your log CSVs anywhere and load them via file dialog.
- The ICA plot requires a discharge segment of reasonable duration. For very short pulses (< 30 s), ICA will be minimal — SOH is then driven by Rint alone.
