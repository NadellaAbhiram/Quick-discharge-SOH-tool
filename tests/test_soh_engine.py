"""
test_soh_engine.py — Unit tests for SOH estimation engine.

Tests core algorithm functions: OCV measurement, R_DC extraction,
Coulomb counting, and window-based SOH estimation.
"""

import math
import pytest
import numpy as np
import pandas as pd
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from soh_engine import (
    measure_ocv,
    get_discharge_segment,
    measure_surge,
    measure_surge_variable_current,
    ir_correct,
    soh_fullcycle,
    extract_window_features,
    soh_from_window_features,
    analyse,
)
from config import CELL_COLS, DESIGN_CAP_mAh, CUTOFF_V_CELL


def create_simple_discharge_df(
    duration_s: int = 1000,
    current_mA: float = 6000.0,
    ocv_start_V: float = 4.14,
    r_dc_mOhm: float = 20.0,
) -> pd.DataFrame:
    """
    Create a minimal discharge DataFrame for testing.
    Simulates discharge with constant current.
    """
    n_samples = duration_s // 2  # 2-second intervals
    time_array = np.arange(0, n_samples * 2, 2, dtype=float)

    # Simulate voltage drop from OCV to end voltage
    end_ocv_V = 3.50  # Drop to 3.5V by end
    voltage_drop = (ocv_start_V - end_ocv_V) * 1000.0  # mV
    v_ocv_array = np.linspace(ocv_start_V, end_ocv_V, n_samples) * 1000.0  # mV

    # IR drop: V_measured = V_OCV - I*R/N_parallel
    # For 3p pack: I_per_cell = 6000mA / 3 = 2000mA = 2A
    ir_drop_mV = (current_mA / 3) * r_dc_mOhm / 1000.0  # mV
    v_measured = v_ocv_array - ir_drop_mV

    # Create cells (6 cells in series, assume balanced)
    data = {
        "ElapsedTime": time_array,
        "Current": np.full(n_samples, -current_mA),  # negative for discharge
    }

    for i, col in enumerate(CELL_COLS):
        data[col] = v_measured / 6  # Distribute voltage across series cells

    return pd.DataFrame(data)


class TestOCVMeasurement:
    """Test OCV extraction from pre-discharge idle period."""

    def test_ocv_with_idle_period(self):
        """OCV measured from idle rows before discharge starts."""
        df = pd.DataFrame({
            "ElapsedTime": [0, 1, 2, 3, 4, 5],
            "Current": [0, 0, 0, -1000, -1000, -1000],
            "CellVolt1": [4140, 4140, 4140, 4100, 4080, 4060],
            "CellVolt2": [4140, 4140, 4140, 4100, 4080, 4060],
            "CellVolt3": [4140, 4140, 4140, 4100, 4080, 4060],
            "CellVolt4": [4140, 4140, 4140, 4100, 4080, 4060],
            "CellVolt5": [4140, 4140, 4140, 4100, 4080, 4060],
            "CellVolt6": [4140, 4140, 4140, 4100, 4080, 4060],
        })

        ocv = measure_ocv(df)
        assert abs(ocv - 4.140) < 0.001, f"Expected OCV ~4.140V, got {ocv:.3f}V"

    def test_ocv_no_idle_returns_nan(self):
        """OCV returns NaN if no pre-discharge idle found."""
        df = pd.DataFrame({
            "ElapsedTime": [0, 1, 2],
            "Current": [-1000, -1000, -1000],
            "CellVolt1": [4000, 3900, 3800],
            "CellVolt2": [4000, 3900, 3800],
            "CellVolt3": [4000, 3900, 3800],
            "CellVolt4": [4000, 3900, 3800],
            "CellVolt5": [4000, 3900, 3800],
            "CellVolt6": [4000, 3900, 3800],
        })

        ocv = measure_ocv(df)
        assert math.isnan(ocv), "Expected NaN for OCV with no idle period"


class TestDischargeSegment:
    """Test discharge segment extraction and Ah calculation."""

    def test_discharge_segment_extraction(self):
        """Extract longest continuous discharge block."""
        df = pd.DataFrame({
            "ElapsedTime": [0, 1, 2, 3, 4, 5, 6, 7],
            "Current": [0, 0, -1000, -1000, -1000, 0, 0, 0],
            "CellVolt1": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
            "CellVolt2": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
            "CellVolt3": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
            "CellVolt4": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
            "CellVolt5": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
            "CellVolt6": [4140, 4140, 4100, 4080, 4060, 4050, 4050, 4050],
        })

        seg = get_discharge_segment(df)

        assert len(seg) == 3, f"Expected 3 discharge samples, got {len(seg)}"
        assert "cum_mAh" in seg.columns, "cum_mAh column missing"
        assert seg["cum_mAh"].iloc[-1] > 0, "Cumulative Ah should be positive"


class TestSurge:
    """Test DC resistance extraction from surge."""

    def test_surge_constant_current(self):
        """R_DC extracted from stable current region."""
        df = create_simple_discharge_df(
            duration_s=100,
            current_mA=6000.0,
            ocv_start_V=4.14,
            r_dc_mOhm=20.0,
        )

        ocv = measure_ocv(df)
        seg = get_discharge_segment(df)
        surge = measure_surge(seg, ocv)

        # R_DC should be ~20 mOhm (may vary due to simulation)
        assert 15 < surge.R_dc_cell_mOhm < 30, f"Expected R_DC ~20 mOhm, got {surge.R_dc_cell_mOhm}"


class TestCoulombCounting:
    """Test full-cycle SOH estimation via Coulomb counting."""

    def test_coulomb_counting_full_discharge(self):
        """SOH calculated from measured Ah vs design capacity."""
        df = create_simple_discharge_df(
            duration_s=5000,
            current_mA=2000.0,
            ocv_start_V=4.20,
            r_dc_mOhm=20.0,
        )

        seg = get_discharge_segment(df)
        soh_pct, Q_mAh = soh_fullcycle(seg)

        # Check that SOH is in reasonable range (>50%)
        assert 50 < soh_pct < 120, f"SOH {soh_pct}% out of expected range"


class TestWindowEstimation:
    """Test short-window SOH feature extraction and estimation."""

    def test_extract_window_features(self):
        """Extract dV/dAh, V@500, and other features from window."""
        df = create_simple_discharge_df(
            duration_s=1000,
            current_mA=5000.0,
            ocv_start_V=4.14,
            r_dc_mOhm=20.0,
        )

        seg = get_discharge_segment(df)
        ocv = measure_ocv(df)

        features = extract_window_features(seg, 20.0, ocv, window_s=900)

        assert not math.isnan(features.dV_dAh), "dV_dAh should not be NaN"
        assert 0 < features.dV_dAh < 1.0, f"dV_dAh {features.dV_dAh} out of range"
        assert features.confidence in ["HIGH", "MEDIUM", "LOW"]

    def test_soh_from_window_features(self):
        """Window features map to SOH estimate via IDW interpolation."""
        df = create_simple_discharge_df(
            duration_s=1000,
            current_mA=5000.0,
            ocv_start_V=4.14,
            r_dc_mOhm=20.0,
        )

        seg = get_discharge_segment(df)
        ocv = measure_ocv(df)
        features = extract_window_features(seg, 20.0, ocv, window_s=900)
        soh = soh_from_window_features(features)

        assert 50 < soh < 110, f"SOH {soh}% out of expected range"


class TestFullAnalysis:
    """Integration test: full analysis pipeline."""

    def test_analyse_full_discharge(self):
        """Full analysis on simulated discharge."""
        df = create_simple_discharge_df(
            duration_s=3000,
            current_mA=5000.0,
            ocv_start_V=4.14,
            r_dc_mOhm=21.0,
        )

        result = analyse(df, window_s=900)

        # Check that major fields are populated
        assert result.V_ocv_cell is not None
        assert result.R_dc_cell_mOhm is not None
        assert result.SOH_cc_pct is not None
        assert result.SOH_window_pct is not None
        assert 50 < result.SOH_cc_pct < 120


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
