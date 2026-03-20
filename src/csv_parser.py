"""
csv_parser.py — Load and normalize BMS discharge logs.

Supports two formats:
  1. Format A — Simple (30–31 columns): Sample, DateTime, ElapsedTime, Voltage, Current, ..., CellVolt1..6
  2. Format B — BQ40z80 full (178 columns): Skips 14 metadata lines, then standard header

Auto-detects format, unit (mV vs V), and returns normalized DataFrame.
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import numpy as np

from config import CELL_COLS, TEMP_COL, TEMP_COL_ALIASES


def is_excel_file(file_path: Path) -> bool:
    """
    Check if a file is actually an Excel file (ZIP magic bytes PK)
    regardless of its extension.
    """
    with open(file_path, "rb") as f:
        return f.read(2) == b"PK"


def autodetect_format(file_path: Path) -> str:
    """
    Detect CSV format by inspecting first few lines and column count.

    Returns:
        "EXCEL" for Excel files masquerading as CSV
        "A" for simple format (30–35 cols)
        "B" for BQ40z80 full format (>100 cols or metadata header present)
    """
    if is_excel_file(file_path):
        return "EXCEL"

    with open(file_path, encoding="utf-8", errors="replace") as f:
        first_line = f.readline().strip()

    # Format B starts with metadata, no "Sample" in first row
    if "Sample" not in first_line:
        return "B"

    col_count = len(first_line.split(","))
    if col_count > 100:
        return "B"

    return "A"


def load_format_a(file_path: Path) -> pd.DataFrame:
    """
    Load simple CSV format (30–31 columns).
    Expected header: Sample, DateTime, ElapsedTime, Voltage, Current, ..., CellVolt1..6
    """
    df = pd.read_csv(file_path, low_memory=False, encoding="utf-8", encoding_errors="replace")
    return df


def load_format_excel(file_path: Path) -> pd.DataFrame:
    """
    Load Excel file (.xls/.xlsx or .csv files that are actually Excel).
    """
    df = pd.read_excel(file_path)
    return df


def load_format_b(file_path: Path) -> pd.DataFrame:
    """
    Load BQ40z80 full format (178 columns).
    Skips first 14 lines of metadata, then reads standard CSV.
    """
    with open(file_path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    # Find the line that starts with "Sample" (actual header)
    skip_rows = 0
    for i, line in enumerate(lines):
        if line.strip().startswith("Sample"):
            skip_rows = i
            break

    df = pd.read_csv(file_path, skiprows=skip_rows, low_memory=False)
    return df


def normalise_temp_column(df: pd.DataFrame) -> pd.DataFrame:
    """
    Rename any recognised temperature alias to the canonical TEMP_COL name.

    Iterates TEMP_COL_ALIASES in priority order; the first alias found in the
    DataFrame columns is renamed to TEMP_COL (unless it is already TEMP_COL).
    All other aliases are left unchanged so as not to silently drop columns.
    If no alias is found the DataFrame is returned unmodified — temperature
    support is optional and the engine falls back to 25 °C when absent.
    """
    if TEMP_COL in df.columns:
        return df  # already canonical
    for alias in TEMP_COL_ALIASES:
        if alias in df.columns:
            df = df.rename(columns={alias: TEMP_COL})
            break
    return df


def ensure_required_columns(df: pd.DataFrame) -> None:
    """
    Validate that required columns exist. Raises ValueError if missing.
    Temperature column (TEMP_COL) is optional — not checked here.
    """
    required = ["ElapsedTime", "Current"] + CELL_COLS
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")


def detect_voltage_unit(df: pd.DataFrame) -> str:
    """
    Detect if cell voltages are in mV or V by inspecting CellVolt1 max value.

    Returns:
        "mV" if max(CellVolt1) > 100
        "V" if max(CellVolt1) < 10
        Raises ValueError if ambiguous
    """
    max_val = df[CELL_COLS[0]].max()

    if max_val > 100:
        return "mV"
    elif max_val < 10:
        return "V"
    else:
        raise ValueError(
            f"Ambiguous voltage unit: CellVolt1 max = {max_val}. "
            "Expected either >100 (mV) or <10 (V)."
        )


def normalize_voltages(df: pd.DataFrame, unit: str) -> None:
    """
    Normalize all voltage columns to mV (in-place).
    If already in V, multiply by 1000.
    """
    if unit == "V":
        for col in CELL_COLS:
            df[col] = df[col] * 1000.0


def normalize_current(df: pd.DataFrame) -> None:
    """
    Ensure Current column is in mA (integer or float).
    Some files have Current in A (convert to mA).
    """
    current_max = df["Current"].abs().max()

    # If max is < 100, assume it's in A, convert to mA
    if current_max < 100:
        df["Current"] = df["Current"] * 1000.0


def sanitize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Clean up DataFrame: handle missing values, duplicates, type conversions.

    Temperature column (TEMP_COL) is handled here if present:
    - Coerced to float (°C assumed — no unit conversion is applied).
    - NaN rows are kept (sparse temperature logging is allowed).
    - Column is NOT required; absent column is silently ignored.
    """
    df = df.copy()

    # Ensure numeric types first
    df["Current"] = pd.to_numeric(df["Current"], errors="coerce")
    for col in CELL_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Optional temperature column — coerce to float, no unit conversion
    if TEMP_COL in df.columns:
        df[TEMP_COL] = pd.to_numeric(df[TEMP_COL], errors="coerce")

    # Convert ElapsedTime to numeric seconds
    if df["ElapsedTime"].dtype == "object":
        # String format — try HH:MM:SS timedelta first
        try:
            df["ElapsedTime"] = pd.to_timedelta(df["ElapsedTime"]).dt.total_seconds()
        except Exception:
            df["ElapsedTime"] = pd.to_numeric(df["ElapsedTime"], errors="coerce")
    else:
        df["ElapsedTime"] = pd.to_numeric(df["ElapsedTime"], errors="coerce")

    # If ElapsedTime looks like milliseconds (max > 1,000,000 for a multi-hour discharge)
    # convert to seconds
    et_max = df["ElapsedTime"].max()
    if et_max > 1_000_000:
        df["ElapsedTime"] = df["ElapsedTime"] / 1000.0

    # Forward-fill small gaps
    df["ElapsedTime"] = df["ElapsedTime"].ffill()

    # Remove duplicate timestamps after normalization
    df = df.drop_duplicates(subset=["ElapsedTime"], keep="first")

    return df


def load(file_path: str | Path) -> pd.DataFrame:
    """
    Load and normalize a BMS discharge CSV file.

    Parameters
    ----------
    file_path : str or Path
        Path to the CSV file (Format A or B)

    Returns
    -------
    pd.DataFrame
        Normalized DataFrame with:
        - Voltage columns in mV
        - Current in mA
        - ElapsedTime in seconds
        - Ready for SOH analysis

    Raises
    ------
    ValueError
        If required columns missing, format ambiguous, or parsing fails
    FileNotFoundError
        If file does not exist
    """
    file_path = Path(file_path)

    if not file_path.exists():
        raise FileNotFoundError(f"CSV file not found: {file_path}")

    # Detect and load format
    fmt = autodetect_format(file_path)
    if fmt == "EXCEL":
        df = load_format_excel(file_path)
    elif fmt == "A":
        df = load_format_a(file_path)
    else:
        df = load_format_b(file_path)

    # Rename any temperature alias to canonical TEMP_COL before validation
    df = normalise_temp_column(df)

    # Validate required columns exist (temperature is optional, not checked)
    ensure_required_columns(df)

    # Detect and normalize voltage unit
    unit = detect_voltage_unit(df)
    normalize_voltages(df, unit)

    # Normalize current
    normalize_current(df)

    # Clean up
    df = sanitize_dataframe(df)

    return df.reset_index(drop=True)
