# Aereo Battery SOH Tool — Claude Code Context

## Project Overview
You are helping develop a **physics-based Battery State of Health (SOH) estimation tool** for UAV battery maintenance at Aereo. The tool is a standalone Windows desktop application built in PyQt6.

**No ML models are used. All analysis is deterministic, physics-based.**

---

## Pack Specification
| Parameter       | Value                          |
|-----------------|--------------------------------|
| Cell model      | Molicel P42A                   |
| Configuration   | 6S 3P                          |
| Rated capacity  | 12,600 mAh                     |
| Max voltage     | 25.2 V (4.2 V/cell)            |
| Nominal voltage | 21.6 V (3.6 V/cell)            |
| Cutoff voltage  | 15.0 V (2.5 V/cell)            |

---

## Log Format
Logs are exported from the **TI BQ40Z80 EVM** logger as CSV files (~170 columns, ~4s sample interval).

### Columns used (raw ADC only):
| Column          | Signal         | Conversion          |
|-----------------|----------------|---------------------|
| `ElapsedTime`   | Time           | seconds             |
| `Voltage`       | Pack voltage   | mV ÷ 1000 → V       |
| `Current`       | Pack current   | mA ÷ 1000 → A       |
| `CellVolt1–6`   | Cell voltages  | mV ÷ 1000 → V       |

### Current sign convention:
- **Negative current = discharging** (e.g. −5.9 A during discharge)
- **Positive current = charging**
- Discharge threshold: `I < −0.5 A` sustained for ≥ 30 seconds

### Columns explicitly excluded (fuel gauge / unreliable):
`RemCap`, `FullChgCap`, `RSOC`, `ASOC`, `SoH`, `CompRes1–6`, `CycleCnt`, `Temperature`

---

## Analysis Engine (soh_tool.py)

### Pipeline stages:
1. **parse_log(filepath)** — reads CSV, converts units, returns clean DataFrame
2. **detect_segments(df)** — finds charge/discharge segments by current threshold
3. **coulomb_count(df, seg)** — integrates |I|·dt over discharge → capacity in mAh
4. **estimate_rint(df, seg)** — computes ΔV/ΔI at discharge onset → Rint in mΩ
5. **compute_ica(df, seg)** — builds dQ/dV curve with Savitzky-Golay smoothing
6. **compute_soh(Q_mah, Rint_mOhm, baseline)** — fuses metrics into final SOH%
7. **cell_balance_stats(df)** — per-cell min/mean/max and imbalance in mV

### SOH fusion formula:
```
SOH_final = SOH_cap × 0.65 + SOH_rint × 0.35
```
If no baseline is set, SOH = SOH_cap only (Rint component dropped).

### SOH condition thresholds:
| SOH %  | Condition |
|--------|-----------|
| ≥ 85   | GOOD      |
| 70–84  | FAIR      |
| 50–69  | DEGRADED  |
| < 50   | REPLACE   |

---

## Application Architecture (PyQt6)

### UI layout:
- **Left panel** — battery database list (`battery_db.json`), load/remove entries
- **Center panel** — 4-tab plot area (pyqtgraph):
  - Tab 1: Pack V and I vs time, discharge region shaded
  - Tab 2: ICA (dQ/dV) with baseline overlay
  - Tab 3: Per-cell voltage (6 cells, colour coded)
  - Tab 4: Discharge segment detail with Rint annotation
- **Right panel** — live metrics: SOH%, condition badge, capacity, fade, Rint, cell imbalance, battery ID input, save/export buttons
- **Toolbar** — Load CSV, Set as Baseline, PDF Report, HTML Report

### Persistence:
- `baseline.json` — reference battery profile (capacity, Rint, ICA curve)
- `battery_db.json` — all analysed batteries with SOH summary

### Threading:
- Analysis runs in `AnalysisWorker(QThread)` to keep UI responsive
- Signals: `progress(int, str)`, `finished(dict)`, `error(str)`

---

## Report Outputs
- **PDF** — via `reportlab`, dark-themed, field-ready, includes: SOH summary, capacity table, Rint table, cell balance table
- **HTML** — standalone file, dark dashboard style, includes metric cards + all tables, suitable for lab display

---

## Tech Stack
| Component   | Library              |
|-------------|----------------------|
| UI          | PyQt6                |
| Plots       | pyqtgraph            |
| Numerics    | numpy, scipy, pandas |
| Reports     | reportlab (PDF)      |
| Build       | PyInstaller (→ .exe) |

### Build command (Windows):
```
pyinstaller --onefile --windowed --name "Aereo_SOH_Tool" soh_tool.py
```

---

## Design Constraints
- **No ML** — everything must be deterministic and physics-derived
- **No fuel gauge columns** — only ElapsedTime, Voltage, Current, CellVolt1–6
- **Discharge-side capacity only** — charge-side coulomb counting is contaminated by balancing current
- **Standalone .exe** — no Python dependency on target Windows machine
- **Two report formats** — PDF for field technicians, HTML for lab dashboard

---

## Known Behaviour
- Current sign: discharge is negative (already handled in parser)
- Sample log confirmed: 2550 rows, ~4s interval, discharge detected from ~25V → ~17V over ~167 minutes
- Cell 7 column (`CellVolt7`) is always 0 — ignored (6S pack, not 7S)
- `battery_db.json` and `baseline.json` are stored alongside the `.py` or `.exe`

---

## What You Can Help With
When asked, you can:
- Add features (e.g. batch processing multiple CSVs, trend plots across battery database, degradation curves)
- Debug analysis edge cases (e.g. partial discharge logs, rest periods mid-log)
- Improve Rint estimation (e.g. handle cases where current step is gradual)
- Extend the ICA analysis (e.g. peak detection, area quantification)
- Improve report formatting
- Optimise the build / packaging
- Add a pulse test mode for short (30s–2min) discharge pulses
- Add SOH interpolation across the 10-battery calibration database
