# Battery SOH Estimator

A Windows desktop application for estimating the State of Health (SOH) of **Molicel P42A 6s3p** battery packs from BMS discharge logs.

## Features

- **Coulomb Counting**: Gold-standard full-cycle SOH estimation
- **Window-Based Estimation**: Quick SOH from 10–15 min partial discharge
- **IR Correction**: Removes internal resistance effects for accurate OCV
- **Variable Current Support**: Handles pulsed/random discharge profiles
- **CSV Format Auto-Detection**: Works with simple and BQ40z80 full formats
- **Detailed Reports**: Text and JSON output with cell imbalance warnings
- **OneDrive Integration**: Save CSV and reports to your OneDrive (optional)

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Run the App

```bash
python src/main.py
```

### 3. Analyse a CSV File

1. Click **"Browse"** to select a BMS discharge CSV
2. Choose window duration (10, 15, or 20 min)
3. Click **"Analyse All"**
4. Results appear in the table and a discharge curve is plotted

## Algorithm Overview

### Full-Cycle SOH (Coulomb Counting)
- Integrates discharge current over time: `Q = ∫I dt`
- Clips at 2.5 V/cell cutoff
- `SOH% = (Q_measured / 12600 mAh) × 100`

### Window-Based SOH
Extracts four features from a 15-min discharge window:
- **dV/dAh** (mV per Ah): Voltage drop per unit charge — strongest predictor (r = -0.84)
- **V@500mAh**: OCV at 500 mAh withdrawn (r = 0.70)
- **V_OCV**: Starting OCV (r = 0.44)
- **R_DC**: DC internal resistance (r = 0.20)

Maps features to SOH via **Inverse-Distance Weighted (IDW)** interpolation on empirical reference table.

### Confidence Levels
- **HIGH**: Window reaches below 3.85 V/cell (curved NMC region)
- **MEDIUM**: Window in 3.85–3.95 V
- **LOW**: Window stays above 3.95 V (flat region, ±8–10% accuracy)

## CSV Format Support

Autodetects two formats:
- **Format A** (Simple): 30–31 columns with basic BMS data
- **Format B** (BQ40z80): 178-column full battery management data

## Configuration

Edit `src/config.py` to:
- Change pack specifications (if not P42A 6s3p)
- Adjust IDW interpolation weights
- Customize reference table

## Building Standalone Executable

```bash
build.bat
```

Creates `dist/BatterySOH.exe` (one-file, no installation required).

## OneDrive Setup (Optional)

1. Register an Azure AD app: [See instructions](scripts/register_azure_app.md)
2. Get your Client ID from Azure Portal
3. Enter it in the **Settings** tab
4. Click **"Sign in with Microsoft"** on the **OneDrive Sync** tab
5. Upload CSVs and reports

## Project Structure

```
battery_soh_app/
├── src/
│   ├── main.py              # CustomTkinter GUI
│   ├── soh_engine.py        # SOH algorithms
│   ├── csv_parser.py        # CSV loading & normalization
│   ├── report.py            # Report generation
│   ├── onedrive.py          # MSAL + Graph API
│   └── config.py            # Pack specs & constants
├── tests/
│   └── test_soh_engine.py   # Unit tests
├── assets/
│   └── icon.ico             # App icon
├── build.bat                # PyInstaller build script
├── requirements.txt         # Python dependencies
└── README.md
```

## Known Limitations

- Requires discharge data to estimate SOH (no charge-only data)
- Window-based SOH has ±8–10% accuracy if discharge stays in flat region
- Current profile must be >500 mA (USB charge currents ignored)

## Testing

```bash
pytest tests/test_soh_engine.py -v
```

## License

Internal use only.

## Contact

For issues or questions about the algorithm, see `CLAUDE.md` for full technical details.
