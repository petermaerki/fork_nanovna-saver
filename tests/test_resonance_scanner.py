"""Tests for the resonance scanner using raw S1P measurement files."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from NanoVNASaver.vna_resonance import vna_scan_peter
from NanoVNASaver.vna_resonance.resonance_worker import NanoVnaResonanceScanner
from NanoVNASaver.vna_resonance.utils import RAW_DATA_DIR, SweepConfig
from NanoVNASaver.vna_resonance.vna_scan_peter import (
    DataSource,
    FileDataSource,
    ResonanceScanner,
    ScanState,
)

_S1P_FILES = sorted(RAW_DATA_DIR.glob("*.s1p")) if RAW_DATA_DIR.is_dir() else []

# Files verified to reach GOOD_SCAN in the reference implementation.
# Files not listed here are allowed to terminate with resonance_lost.
_MUST_REACH_GOOD_SCAN = {
    "20260820_1739_baby_swr_1p6_330grad_7MHz",
    "20260820_1754_baby_swr_1p5_330grad_21MHz",
    "20260820_1804_baby_swr_1p3_330grad_29MHz",
    "20260820_1824_midi_swr_1p6_330grad_4MHz",
    "20260820_1831_midi_swr_2p5_330grad_7MHz",
    "20260827_1344_antenne_14p1MHz",
    "20260827_1419_antenne_24p9MHz",
    "20260916_1546_no_mesh__7p1MHz",
    "20260916_1551_no_mesh__18p1MHz",
    "20260916_1628_mesh_7p1MHz",
    "20260916_1634_mesh_18p1MHz",
    "20260916_1639_mesh_25p0MHz",
    "20261027_0939_tubby_indoor_saa2_1p8MHz",
    "20261027_1418_baby_hb9pwd_swr_1p2_7p1MHz",
    "20261027_1426_baby_hb9pwd_swr_1p4_18p1MHz",
    "20261027_1433_baby_hb9pwd_swr_2p6_28p8MHz",
    "20261102_0907_tubby_indoor_saa2_3p6MHz",
    "20261102_0952_tubby_indoor_saa2_5p4MHz",
    "20261102_0958_tubby_indoor_saa2_7p1MHz",
    "20261102_1457_tubby_indoor_saa2_10p1MHz",
    "20261123_1521_pcb_jana_50p1MHz",
    "20261123_1643_pcb_jana_28p1MHz",
    "20261123_1655_pcb_jana_24p9MHz",
    "20261123_1713_pcb_jana_21p1MHz",
    "20261123_1722_pcb_jana_18p1MHz",
    "20261123_1730_pcb_jana_14p1MHz",
    "20261123_1740_pcb_jana_10p1MHz",
    "20261123_1748_pcb_jana_7p0MHz",
    "F4WDO_magl_10m",
    "F4WDO_magl_15m",
    "F4WDO_magl_20m",
}


@pytest.mark.skipif(not _S1P_FILES, reason="raw_test_data directory not found")
@pytest.mark.parametrize("s1p_path", _S1P_FILES, ids=lambda p: p.stem)
def test_resonance_scanner_runs_without_error(s1p_path):
    """Scanner must complete without raising an exception within 20 steps."""
    source = FileDataSource(s1p_path)
    scanner = ResonanceScanner(source)
    must_reach = s1p_path.stem in _MUST_REACH_GOOD_SCAN

    for step in range(1, 21):
        result = scanner.step()
        if result.state_after == ScanState.GOOD_SCAN:
            return  # success for all cases
        if result.state_after == ScanState.INITIAL_SCAN and step > 1:
            if must_reach:
                pytest.fail(
                    f"{s1p_path.stem}: resonance lost at step {step},"
                    " expected GOOD_SCAN"
                )
            return  # graceful resonance_lost – acceptable

    if must_reach:
        pytest.fail(f"{s1p_path.stem}: did not reach GOOD_SCAN within 20 steps")


class _TrackingSource(DataSource):
    @property
    def f_min_hz(self) -> float:
        return 1.5e6

    @property
    def f_max_hz(self) -> float:
        return 60e6

    def measure(self, freqs_hz: np.ndarray) -> np.ndarray:
        return np.exp(1j * np.linspace(-1, 1, len(freqs_hz)))


@pytest.mark.parametrize("drift_steps", [-1.01, -1, -0.5, 0, 0.5, 1, 1.01])
@pytest.mark.parametrize("segmented", [False, True])
def test_good_scan_smooths_small_drift_and_recentres_large_drift(
    monkeypatch, drift_steps, segmented
):
    center = 7e6
    offsets = (
        np.array([-10000, -7000, -4000, -1500, -500,
                  500, 1500, 4000, 7000, 10000])
        if segmented else np.linspace(-10000, 10000, 21)
    )
    grid = center + offsets
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.0001)
    source = _TrackingSource()
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.GOOD_SCAN
    scanner._tau_best = 0.0
    scanner._f_lo, scanner._f_hi = grid[0], grid[-1]
    scanner._step_ratio = 1.0001
    scanner._bint_last = 4000.0
    drift = drift_steps * 1000
    detected = center + drift
    monkeypatch.setattr(
        scanner, "_measure", lambda: (cfg, grid, source.measure(grid))
    )
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: detected)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: 5000.0)

    result = scanner.step()

    assert result.state_after == ScanState.GOOD_SCAN
    assert result.f_res == detected
    assert result.bint_est == 5000.0
    expected_shift = drift * 0.05 if abs(drift_steps) <= 1 else drift
    next_center = (scanner._f_lo + scanner._f_hi) / 2
    assert next_center - center == pytest.approx(expected_shift, abs=1e-8)
    if abs(drift_steps) <= 1:
        grid = grid + expected_shift
        scanner.step()
        next_center = (scanner._f_lo + scanner._f_hi) / 2
        assert next_center - center == pytest.approx(drift * 0.0975, abs=1e-8)


def test_hardware_scan_can_increase_points_after_a_small_segment():
    vna = SimpleNamespace(
        datapoints=9,
        sweep_points_max=101,
        sweep_max_freq_hz=60e6,
        setSweep=Mock(),
    )
    vna.readValues = Mock(side_effect=lambda _: [0j] * vna.datapoints)
    scanner = NanoVnaResonanceScanner(
        SimpleNamespace(vna=vna),
        6.9e6,
        7.1e6,
        (7.1 / 6.9) ** (1 / 29),
    )

    for _ in range(2):
        cfg, grid, gamma = scanner._measure()
        assert cfg.segments == 1
        assert cfg.points_per_segment == 31
        assert vna.datapoints == 31
        assert len(grid) == len(gamma) == 31
    assert vna.setSweep.call_count == 2
