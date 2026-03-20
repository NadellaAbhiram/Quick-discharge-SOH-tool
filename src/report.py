"""
report.py -- Generate SOH analysis reports in text and JSON formats.

Produces human-readable .txt and machine-readable .json reports
for each battery analysis.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from soh_engine import SOHResult
from config import PACK_NAME, DESIGN_CAP_mAh


def generate_text_report(result: SOHResult, source_filename: str) -> str:
    """
    Generate a human-readable text report.

    Parameters
    ----------
    result : SOHResult
        Analysis result from soh_engine.analyse()
    source_filename : str
        Original CSV filename (for reference)

    Returns
    -------
    str
        Formatted report text
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        f"Battery SOH Report -- {PACK_NAME}",
        f"Generated: {timestamp}",
        f"File: {source_filename}",
        "-" * 50,
    ]

    # OCV and basic measurements
    if result.V_ocv_cell is not None:
        lines.append(f"V_OCV (pre-discharge):    {result.V_ocv_cell:.3f} V/cell")
    if result.I_stable_A is not None:
        lines.append(f"Discharge current:        {result.I_stable_A:.2f} A (avg)")
    if result.R_dc_cell_mOhm is not None:
        lines.append(f"R_DC (per cell):         {result.R_dc_cell_mOhm:.1f} mOhm")
    if result.surge_mV is not None:
        lines.append(f"Surge voltage:           {result.surge_mV:.1f} mV/cell")

    lines.append("-" * 50)

    # SOH estimates
    if result.SOH_cc_pct is not None:
        lines.append(
            f"SOH -- Full cycle (CC):    {result.SOH_cc_pct:.1f}%  "
            f"[Q={result.Q_measured_mAh:.0f} mAh / {DESIGN_CAP_mAh} mAh design]"
        )
    if result.SOH_window_pct is not None:
        std_str = (
            f" +/- {result.window_std:.1f}%"
            if getattr(result, "window_std", None) is not None
            else ""
        )
        lines.append(
            f"SOH -- GPR (15-min):       {result.SOH_window_pct:.1f}%{std_str}  "
            f"[confidence: {result.window_confidence}]"
        )
    if getattr(result, "SOH_delta_soc_pct", None) is not None:
        soc_str = ""
        if getattr(result, "soc_start_pct", None) is not None:
            soc_str = (
                f"  [SOC {result.soc_start_pct:.1f}% -> {result.soc_end_pct:.1f}%, "
                f"dSOC={result.delta_soc_pct:.1f}%]"
            )
        lines.append(f"SOH -- ΔSOC method:        {result.SOH_delta_soc_pct:.1f}%{soc_str}")

    # ICA results (full-discharge only)
    ica = getattr(result, "ica_result", None)
    if ica is not None and (ica.peak_a_v is not None or ica.peak_b_v is not None):
        lines.append("-" * 50)
        lines.append("ICA (Incremental Capacity Analysis):")
        if ica.peak_a_v is not None:
            lines.append(f"  Peak A: {ica.peak_a_v:.3f} V  amp={ica.peak_a_amp:.0f} mAh/V  area={ica.peak_a_area:.0f} mAh")
        if ica.peak_b_v is not None:
            lines.append(f"  Peak B: {ica.peak_b_v:.3f} V  amp={ica.peak_b_amp:.0f} mAh/V  area={ica.peak_b_area:.0f} mAh")
        if ica.peak_ratio is not None:
            lines.append(f"  A/B ratio: {ica.peak_ratio:.3f}  (rises with degradation)")

    lines.append("-" * 50)

    # Cell voltages at start
    if result.cell_voltages_start:
        lines.append("Cell voltages at start:")
        for i, v in enumerate(result.cell_voltages_start, start=1):
            lines.append(f"  Cell {i}: {v:.3f} V")
        if result.max_imbalance_mV is not None:
            lines.append(f"Max imbalance: {result.max_imbalance_mV:.1f} mV")

    # Notes and warnings
    if result.notes:
        lines.append("-" * 50)
        lines.append("NOTES:")
        for note in result.notes:
            lines.append(f"* {note}")

    return "\n".join(lines)


def generate_json_report(result: SOHResult, source_filename: str) -> dict:
    """
    Generate a machine-readable JSON report.

    Parameters
    ----------
    result : SOHResult
        Analysis result from soh_engine.analyse()
    source_filename : str
        Original CSV filename

    Returns
    -------
    dict
        JSON-serializable report dictionary
    """
    ica = getattr(result, "ica_result", None)
    return {
        "pack": "P42A_6s3p",
        "design_cap_mAh": DESIGN_CAP_mAh,
        "timestamp": datetime.now().isoformat(),
        "source_file": source_filename,
        # Measurements
        "V_ocv_cell_V": result.V_ocv_cell,
        "V_ocv_end_cell_V": getattr(result, "V_ocv_end_cell", None),
        "I_stable_A": result.I_stable_A,
        "R_dc_cell_mOhm": result.R_dc_cell_mOhm,
        "surge_mV": result.surge_mV,
        "cell_temp_c": getattr(result, "cell_temp_c", None),
        "cell_voltages_start_V": result.cell_voltages_start,
        "max_imbalance_mV": result.max_imbalance_mV,
        # SOH estimates
        "SOH_cc_pct": result.SOH_cc_pct,
        "Q_measured_mAh": result.Q_measured_mAh,
        "SOH_gpr_pct": result.SOH_window_pct,
        "SOH_gpr_std_pct": getattr(result, "window_std", None),
        "window_confidence": result.window_confidence,
        "SOH_delta_soc_pct": getattr(result, "SOH_delta_soc_pct", None),
        "soc_start_pct": getattr(result, "soc_start_pct", None),
        "soc_end_pct": getattr(result, "soc_end_pct", None),
        "delta_soc_pct": getattr(result, "delta_soc_pct", None),
        # ICA
        "ica_peak_a_v": ica.peak_a_v if ica else None,
        "ica_peak_a_amp_mAhV": ica.peak_a_amp if ica else None,
        "ica_peak_a_area_mAh": ica.peak_a_area if ica else None,
        "ica_peak_b_v": ica.peak_b_v if ica else None,
        "ica_peak_b_amp_mAhV": ica.peak_b_amp if ica else None,
        "ica_peak_b_area_mAh": ica.peak_b_area if ica else None,
        "ica_ab_ratio": ica.peak_ratio if ica else None,
        # Notes
        "notes": result.notes,
    }


def save_reports(
    result: SOHResult,
    source_csv_path: str | Path,
    output_dir: str | Path | None = None,
) -> tuple[Path, Path]:
    """
    Save text and JSON reports to disk.

    Parameters
    ----------
    result : SOHResult
        Analysis result from soh_engine.analyse()
    source_csv_path : str or Path
        Path to original CSV file
    output_dir : str or Path, optional
        Directory to save reports. Defaults to same as source CSV.

    Returns
    -------
    tuple[Path, Path]
        (path_to_txt_report, path_to_json_report)
    """
    source_path = Path(source_csv_path)
    output_path = Path(output_dir) if output_dir else source_path.parent

    # Generate filename base from CSV (e.g., "88p8_pack" from "88p8_pack.csv")
    base_name = source_path.stem

    # Generate reports
    txt_content = generate_text_report(result, source_path.name)
    json_data = generate_json_report(result, source_path.name)

    # Write text report
    txt_path = output_path / f"{base_name}_SOH_report.txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(txt_content)

    # Write JSON report
    json_path = output_path / f"{base_name}_SOH_report.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f, indent=2)

    return txt_path, json_path
