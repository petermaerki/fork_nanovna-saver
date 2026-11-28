"""Tests for the resonance scanner using raw S1P measurement files."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from NanoVNASaver.vna_resonance import vna_scan_peter
from NanoVNASaver.vna_resonance.resonance_worker import (
    NanoVnaDataSource,
    NanoVnaResonanceScanner,
)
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


@pytest.mark.parametrize("pts", [4, 12])
@pytest.mark.parametrize(
    ("name", "expected_hz"),
    [
        ("20261127_1632_tubby_unterkoppelt_29p0MHz.s1p", 29.045e6),
        ("20261127_1638_tubby_unterkoppelt_zwei_resonanzen_9p4MHz.s1p", 29.045e6),
        ("20261127_1645_tubby_ueberkoppelt_zwei_resonanzen_9p5MHz.s1p", 9.548e6),
        ("20261127_1652_tubby_ueberkoppelt_5p6MHz.s1p", 5.65e6),
        ("20261127_1656_tubby_unterkoppelt_5p6MHz.s1p", 5.621e6),
    ],
)
def test_recorded_weak_and_strong_coupling_tracks_stably(name, expected_hz, pts):
    path = RAW_DATA_DIR / name
    if not path.is_file():
        pytest.skip("recorded measurement not available")
    scanner = ResonanceScanner(FileDataSource(path), pts=pts)
    for _ in range(20):
        result = scanner.step()
        if result.state_after == ScanState.GOOD_SCAN:
            break
    assert result.state_after == ScanState.GOOD_SCAN

    frequencies = []
    for _ in range(6):
        result = scanner.step()
        assert result.state_after == ScanState.GOOD_SCAN
        assert result.f_res is not None
        frequencies.append(result.f_res)
    assert np.mean(frequencies) == pytest.approx(expected_hz, abs=5e3)
    assert np.ptp(frequencies) < 1e3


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


def test_hardware_source_defaults_to_30mhz_when_device_max_is_unknown():
    source = NanoVnaDataSource(
        SimpleNamespace(vna=SimpleNamespace(sweep_max_freq_hz=0))
    )

    assert source.f_max_hz == 30_000_000.0


def test_hardware_scan_reduces_step_ratio_until_minimum_and_restores_ui_value():
    vna = SimpleNamespace(
        datapoints=9,
        sweep_points_max=101,
        sweep_max_freq_hz=60e6,
        setSweep=Mock(),
    )
    scanner = NanoVnaResonanceScanner(
        SimpleNamespace(vna=vna), 1.5e6, 60e6, 1.0679
    )

    for failed_searches in range(1, 10):
        if failed_searches == 3:
            scanner._state = ScanState.ZOOM_SCAN
            scanner._step_zoom = lambda: SimpleNamespace(
                state_before=ScanState.ZOOM_SCAN,
                state_after=ScanState.INITIAL_SCAN,
            )
        else:
            scanner._state = ScanState.INITIAL_SCAN
            scanner._step_initial = lambda: SimpleNamespace(
                state_before=ScanState.INITIAL_SCAN,
                state_after=ScanState.INITIAL_SCAN,
            )
        scanner.step()
        scanner._reset()
        assert scanner._step_ratio == pytest.approx(
            max(1.02, 1.0679 - 0.01 * failed_searches)
        )

    scanner._state = ScanState.ZOOM_SCAN
    scanner._step_zoom = lambda: SimpleNamespace(
        state_before=ScanState.ZOOM_SCAN,
        state_after=ScanState.GOOD_SCAN,
    )
    scanner.step()
    scanner._reset()
    assert scanner._step_ratio == pytest.approx(1.0679)


@pytest.fixture
def good_scanner(monkeypatch):
    grid = np.linspace(6.99e6, 7.01e6, 21)
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.0001)
    scanner = ResonanceScanner(_TrackingSource(), avg=200)
    scanner._state = ScanState.GOOD_SCAN
    scanner._tau_best = 0.0
    scanner._f_lo, scanner._f_hi = grid[0], grid[-1]
    scanner._bint_last = 4000.0
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7e6)
    monkeypatch.setattr(vna_scan_peter, "_circle_feasible", lambda _: True)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: 4000.0)
    return scanner, grid, cfg


def test_good_scan_averages_recent_complex_sweeps(good_scanner, monkeypatch):
    scanner, grid, cfg = good_scanner
    base = np.exp(1j * np.linspace(-1, 1, len(grid)))
    samples = [base + index * (0.01 + 0.02j) for index in range(201)]
    current = samples[0]
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, current))
    monkeypatch.setattr(
        vna_scan_peter, "_detect",
        lambda _, gamma: 7e6 + (gamma[0] - base[0]).real * 100,
    )
    monkeypatch.setattr(
        vna_scan_peter, "_estimate_bint",
        lambda _, gamma, *__: 4000 + (gamma[0] - base[0]).imag * 100,
    )

    for index, current in enumerate(samples):
        result = scanner.step()
        expected = np.mean(samples[max(0, index - 199):index + 1], axis=0)
        np.testing.assert_allclose(result.gamma, expected)
        assert result.f_res == pytest.approx(
            7e6 + (expected[0] - base[0]).real * 100, abs=1e-8, rel=0
        )
        assert result.bint_est == pytest.approx(
            4000 + (expected[0] - base[0]).imag * 100
        )
        assert result.state_after == ScanState.GOOD_SCAN
        assert result.averaged_sweeps == min(index + 1, 200)


def test_good_scan_updates_averaging_window_without_reset(good_scanner, monkeypatch):
    scanner, grid, cfg = good_scanner
    scanner.set_averaging(3)
    current = np.full(len(grid), 0.1 + 0.1j)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, current))
    for value in (0.1, 0.2, 0.3):
        current = np.full(len(grid), value + 0.1j)
        result = scanner.step()
    np.testing.assert_allclose(result.gamma, 0.2 + 0.1j)
    assert result.averaged_sweeps == 3

    for avg, value, expected, count in (
        (2, 0.4, 0.35, 2),
        (1, 0.5, 0.5, 1),
        (4, 0.6, 0.55, 2),
    ):
        scanner.set_averaging(avg)
        current = np.full(len(grid), value + 0.1j)
        result = scanner.step()
        np.testing.assert_allclose(result.gamma, expected + 0.1j)
        assert result.averaged_sweeps == count
        assert result.state_after == ScanState.GOOD_SCAN

    with pytest.raises(ValueError, match="at least 1"):
        scanner.set_averaging(0)
    current = np.full(len(grid), 0.7 + 0.1j)
    result = scanner.step()
    np.testing.assert_allclose(result.gamma, 0.6 + 0.1j)
    assert result.averaged_sweeps == 3


def test_zoom_quarters_spacing_without_bandwidth_estimate(monkeypatch):
    monkeypatch.setattr(vna_scan_peter, "_estimate_tau_linear", lambda *_: 0.0)
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7e6)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: None)
    scanner = ResonanceScanner(_TrackingSource())
    scanner.step()
    for _ in range(3):
        previous_spacing = scanner._zoom_grid_spacing
        assert previous_spacing is not None
        result = scanner.step()
        spacing = float(np.max(np.diff(result.grid)))
        assert previous_spacing / 6 <= spacing <= previous_spacing / 4
        assert 8 <= len(result.grid) <= 16
        assert result.state_after == ScanState.ZOOM_SCAN
        assert scanner._f_lo < 7e6 < scanner._f_hi


def test_zoom_accepts_recorded_broad_resonance(monkeypatch):
    source = FileDataSource(
        Path(__file__).parent / "data" / "resonance_broad_21mhz.s1p"
    )
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.ZOOM_SCAN
    scanner._tau_best = 66.95325863767681e-9
    grid = source._freqs
    gamma = source.measure(grid)
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.01)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, gamma))

    result = scanner.step()

    assert result.bint_est == pytest.approx(640_845, abs=100)
    assert result.bint_est is not None
    assert result.f_res is not None
    assert result.bint_est > 0.02 * result.f_res
    assert result.state_after == ScanState.ZOOM_SCAN
    monkeypatch.delattr(scanner, "_measure")
    assert scanner.step().state_after == ScanState.GOOD_SCAN
    assert scanner.step().state_after == ScanState.GOOD_SCAN


def test_zoom_adapts_independently_then_switches_to_ui_good_points(monkeypatch):
    monkeypatch.setattr(vna_scan_peter, "_estimate_tau_linear", lambda *_: 0.0)
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7e6)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: 100e3)
    monkeypatch.setattr(vna_scan_peter, "_circle_feasible", lambda *_: True)
    scanner = ResonanceScanner(_TrackingSource(), pts=8)
    initial = scanner.step()
    assert initial.state_after == ScanState.ZOOM_SCAN
    _, zoom_grid, _ = scanner._measure()

    scanner.set_points(32)
    _, unchanged_grid, _ = scanner._measure()
    np.testing.assert_array_equal(unchanged_grid, zoom_grid)
    zoom = scanner.step()
    assert zoom.state_after == ScanState.ZOOM_SCAN
    _, refined_grid, _ = scanner._measure()
    assert np.max(np.diff(refined_grid)) <= max(
        np.max(np.diff(zoom.grid)) / 4, 100e3 / 5
    )

    for _ in range(10):
        transition = scanner.step()
        assert transition.state_after != ScanState.INITIAL_SCAN
        if transition.state_after == ScanState.GOOD_SCAN:
            break
    assert transition.state_before == ScanState.ZOOM_SCAN
    assert transition.state_after == ScanState.GOOD_SCAN
    assert scanner._step_ratio == pytest.approx(
        (scanner._f_hi / scanner._f_lo) ** (1 / 31)
    )
    _, good_grid, _ = scanner._measure()
    assert np.max(np.diff(good_grid)) < np.max(np.diff(transition.grid))


@pytest.mark.parametrize("was_bint_based", [False, True])
def test_adaptive_zoom_keeps_undersampled_resonance_and_recovers(
    monkeypatch, was_bint_based
):
    grid = np.linspace(6_281_281, 7_134_279, 22)
    actual_resonance = grid[11]
    bandwidth = 4332.94
    tau = 52.511e-9
    source = _TrackingSource()

    def measure(frequencies):
        phase = 2 * np.arctan(2 * (frequencies - actual_resonance) / bandwidth)
        gamma = 0.4 + 0.5 * np.exp(1j * (np.pi + phase))
        return gamma * np.exp(-1j * 4 * np.pi * frequencies * tau)

    monkeypatch.setattr(source, "measure", measure)
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.ZOOM_SCAN
    scanner._f_lo, scanner._f_hi = grid[0], grid[-1]
    scanner._tau_best = tau
    scanner._scan_is_bint_based = was_bint_based
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.01)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, measure(grid)))
    first = scanner.step()
    assert first.f_res == pytest.approx((grid[11] + grid[12]) / 2)
    assert first.bint_est == pytest.approx(bandwidth)
    assert first.state_after == ScanState.ZOOM_SCAN
    assert scanner._f_lo <= actual_resonance <= scanner._f_hi

    monkeypatch.delattr(scanner, "_measure")
    _, refined_grid, _ = scanner._measure()
    assert 8 <= len(refined_grid) <= 16
    previous_spacing = float(np.max(np.diff(grid)))
    assert np.max(np.diff(refined_grid)) <= previous_spacing / 4
    total_points = 0
    total_segments = 0
    for _ in range(3):
        result = scanner.step()
        spacing = float(np.max(np.diff(result.grid)))
        assert spacing <= max(previous_spacing / 4, bandwidth / 5) + 1e-8
        total_points += len(result.grid)
        total_segments += result.cfg.segments
        previous_spacing = spacing
        assert result.state_after != ScanState.INITIAL_SCAN
        if result.state_after == ScanState.GOOD_SCAN:
            break
    assert scanner.state == ScanState.GOOD_SCAN
    assert total_points <= 55
    assert total_segments <= 3


@pytest.mark.parametrize("current_bandwidth", [None, 1000])
def test_zoom_caps_resolution_only_with_current_bandwidth(current_bandwidth):
    scanner = ResonanceScanner(_TrackingSource())
    scanner._state = ScanState.ZOOM_SCAN
    scanner._zoom_grid_spacing = 600
    scanner._step_ratio = 1 + 600 / 50e6
    scanner._bint_last = 1000
    scanner._narrow_around(50e6, current_bandwidth)
    _, grid, _ = scanner._measure()
    spacing = float(np.max(np.diff(grid)))
    if current_bandwidth is None:
        assert spacing <= 600 / 4
    else:
        assert 1000 / 6 <= spacing <= 1000 / 5
    assert len(grid) <= 30


@pytest.mark.parametrize("near_low_limit", [False, True])
def test_zoom_uncertainty_window_stays_within_source_limits(near_low_limit):
    source = _TrackingSource()
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.ZOOM_SCAN
    scanner._zoom_grid_spacing = 40_000
    resonance = (
        source.f_min_hz + 1000 if near_low_limit else source.f_max_hz - 1000
    )
    scanner._narrow_around(resonance, 1000)
    assert scanner._f_lo >= source.f_min_hz
    assert scanner._f_hi <= source.f_max_hz
    assert scanner._f_lo == pytest.approx(resonance - 1000)
    assert scanner._f_hi == pytest.approx(resonance + 1000)


def test_zoom_resolves_bandwidth_below_good_scan_spacing_floor():
    scanner = ResonanceScanner(_TrackingSource())
    scanner._state = ScanState.ZOOM_SCAN
    scanner._zoom_grid_spacing = 10_000
    scanner._bint_last = 1000
    scanner._narrow_around(50e6, 1000)
    previous_spacing = 10_000
    for _ in range(6):
        cfg, grid, _ = scanner._measure()
        spacing = float(np.max(np.diff(grid)))
        assert len(grid) >= 8
        assert cfg.points_per_segment <= 101
        assert spacing <= max(previous_spacing / 4, 1000 / 5) + 1e-8
        if spacing <= 1000 / 5:
            break
        previous_spacing = spacing
        scanner._zoom_grid_spacing = spacing
        scanner._narrow_around(50e6, 1000)
    assert spacing <= 1000 / 5
    assert scanner._step_ratio < vna_scan_peter.MIN_STEP_RATIO


@pytest.mark.parametrize(
    ("state", "expected_arc"),
    [(ScanState.GOOD_SCAN, 270.0), (ScanState.ZOOM_SCAN, 313.1963219673849)],
)
def test_good_targets_270_degrees_while_zoom_keeps_margin(state, expected_arc):
    scanner = ResonanceScanner(_TrackingSource())
    scanner._state = state
    scanner._bint_last = 100e3
    scanner._narrow_around(7e6, 100e3)
    _, grid, _ = scanner._measure()
    phase = 2 * np.arctan(2 * (grid - 7e6) / 100e3)
    gamma = 0.4 + 0.5 * np.exp(1j * (np.pi + phase))
    center, _ = vna_scan_peter._fit_circle(gamma)
    angles = np.unwrap(np.angle(gamma - center))
    arc = np.degrees(np.max(angles) - np.min(angles))
    assert arc == pytest.approx(expected_arc, abs=0.01)


def test_scanner_updates_live_point_density_without_reset():
    scanner = ResonanceScanner(_TrackingSource(), avg=3, pts=12)
    scanner._state = ScanState.GOOD_SCAN
    scanner._narrow_around(7e6, 100e3)
    _, old_grid, old_gamma = scanner._measure()
    scanner._average_good_sweeps(old_grid, old_gamma)
    window = (scanner._f_lo, scanner._f_hi)
    spacings = []
    for pts in (4, 24, 101):
        scanner.set_points(pts)
        _, grid, _ = scanner._measure()
        spacings.append(float(np.max(np.diff(grid))))
        assert (grid[0], grid[-1]) == pytest.approx(window)
        assert scanner.state == ScanState.GOOD_SCAN
        assert np.max(np.diff(grid) / grid[:-1]) <= scanner._step_ratio * (1 + 1e-10)
    assert spacings[1] < 0.4 * spacings[0]
    assert spacings[2] < 0.4 * spacings[1]
    _, count = scanner._average_good_sweeps(old_grid, old_gamma)
    assert count == 2


@pytest.mark.parametrize("pts", [3, 102])
def test_scanner_rejects_points_outside_limits(pts):
    with pytest.raises(ValueError, match="between 4 and 101"):
        ResonanceScanner(_TrackingSource(), pts=pts)
    scanner = ResonanceScanner(_TrackingSource())
    with pytest.raises(ValueError, match="between 4 and 101"):
        scanner.set_points(pts)


@pytest.mark.parametrize("count", [4, 5])
def test_sparse_sweep_detects_resonance_without_detecting_cable_phase(count):
    frequencies = np.linspace(6.9e6, 7.1e6, count)
    phase = 2 * np.arctan(2 * (frequencies - 7e6) / 100e3)
    gamma = 0.4 + 0.5 * np.exp(1j * (np.pi + phase))
    detected = vna_scan_peter._detect(frequencies, gamma)
    assert detected is not None
    assert abs(detected - 7e6) <= np.max(np.diff(frequencies))
    assert vna_scan_peter._circle_feasible(gamma)
    cable_only = 0.5 * np.exp(-1j * 4 * np.pi * frequencies * 50e-9)
    assert vna_scan_peter._detect(frequencies, cable_only) is None


def test_initial_scan_prefers_clear_resonance_dip_over_cable_ripple():
    frequencies = np.linspace(1.5e6, 60e6, 111)
    phase = (
        -4 * np.pi * 20e-9 * frequencies
        + 0.3 * np.sin(2 * np.pi * frequencies / 8e6)
        * (frequencies / 60e6) ** 2
        + 0.02 * np.arctan(2 * (frequencies - 12.4e6) / 150e3)
    )
    magnitude = 0.9 - 0.24 * np.exp(-((frequencies - 12.4e6) / 300e3) ** 2)
    gamma = magnitude * np.exp(1j * phase)
    source = _TrackingSource()
    scanner = ResonanceScanner(source)
    cfg = SweepConfig(1, len(frequencies), [frequencies[0]], [frequencies[-1]], 1.01)
    scanner._measure = lambda: (cfg, frequencies, gamma)

    result = scanner.step()

    assert result.state_after == ScanState.ZOOM_SCAN
    assert abs(result.f_res - 12.4e6) < 400e3
    assert scanner._f_lo < 12.4e6 < scanner._f_hi


@pytest.mark.parametrize(("center", "radius"), [(0.85, 0.01), (0.85, 0.1), (0.15, 0.8)])
@pytest.mark.parametrize("pts", [4, 12])
def test_good_scan_accepts_small_and_large_resonance_circles(
    monkeypatch, center, radius, pts
):
    source = _TrackingSource()

    def measure(frequencies):
        phase = 2 * np.arctan(2 * (frequencies - 7e6) / 100e3)
        return center + radius * np.exp(1j * (np.pi + phase))

    monkeypatch.setattr(source, "measure", measure)
    scanner = ResonanceScanner(source, pts=pts)
    scanner._state = ScanState.GOOD_SCAN
    scanner._f_res = 7e6
    scanner._tau_best = 0.0
    scanner._bint_last = 100e3
    scanner._narrow_around(7e6, 100e3)

    for _ in range(3):
        result = scanner.step()
        assert result.state_after == ScanState.GOOD_SCAN
        assert result.circle_ok
        assert result.f_res == pytest.approx(7e6, abs=40e3)
        assert result.bint_est == pytest.approx(100e3, rel=0.05)


def test_zoom_scan_resolves_weak_resonance(monkeypatch):
    source = _TrackingSource()
    monkeypatch.setattr(
        source, "measure",
        lambda frequencies: 0.85 + 0.01 * np.exp(
            1j * (np.pi + 2 * np.arctan(2 * (frequencies - 7e6) / 100e3))
        ),
    )
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.ZOOM_SCAN
    scanner._f_res = 7e6
    scanner._tau_best = 0.0
    scanner._zoom_grid_spacing = 100e3
    scanner._narrow_around(7e6, None)

    for _ in range(5):
        result = scanner.step()
        assert result.state_after != ScanState.INITIAL_SCAN
        if result.state_after == ScanState.GOOD_SCAN:
            break
    assert result.state_after == ScanState.GOOD_SCAN
    assert result.f_res == pytest.approx(7e6, abs=1000)


def test_good_scan_still_restarts_when_signal_has_no_resonance(monkeypatch):
    source = _TrackingSource()
    monkeypatch.setattr(source, "measure", lambda grid: np.full(len(grid), 0.8 + 0j))
    scanner = ResonanceScanner(source)
    scanner._state = ScanState.GOOD_SCAN
    scanner._f_res = 7e6
    scanner._tau_best = 0.0
    scanner._bint_last = 100e3
    scanner._narrow_around(7e6, 100e3)

    assert scanner.step().state_after == ScanState.INITIAL_SCAN


@pytest.mark.parametrize("count", [4, 12])
def test_circle_fit_rejects_noise_and_resonance_outside_window(count):
    frequencies = np.linspace(7e6 - 120710, 7e6 + 120710, count)
    rng = np.random.default_rng(2026)
    for _ in range(200):
        noise = 0.001 * (rng.normal(size=count) + 1j * rng.normal(size=count))
        assert vna_scan_peter._resolved_circle(frequencies, 0.8 + noise, 0) is None

    phase = 2 * np.arctan(2 * (frequencies - 7.3e6) / 100e3)
    outside = 0.85 + 0.01 * np.exp(1j * (np.pi + phase))
    assert vna_scan_peter._resolved_circle(frequencies, outside, 0) is None


@pytest.mark.parametrize("count", [4, 12])
def test_circle_fit_accepts_noisy_weak_resonance_with_cable_delay(count):
    frequencies = np.linspace(7e6 - 120710, 7e6 + 120710, count)
    rng = np.random.default_rng(2026)
    phase = 2 * np.arctan(2 * (frequencies - 7e6) / 100e3)
    delay = 50e-9
    for _ in range(20):
        noise = 0.0002 * (rng.normal(size=count) + 1j * rng.normal(size=count))
        gamma = (0.85 + 0.01 * np.exp(1j * (np.pi + phase)) + noise) * np.exp(
            -1j * 4 * np.pi * frequencies * delay
        )
        fitted = vna_scan_peter._resolved_circle(frequencies, gamma, delay)
        assert fitted is not None
        assert fitted[0] == pytest.approx(7e6, abs=10e3)
        assert fitted[1] == pytest.approx(100e3, rel=0.1)


def test_circle_fit_failure_is_logged_and_rejected(monkeypatch, caplog):
    def fail_fit(_gamma):
        raise np.linalg.LinAlgError("fit failed")

    monkeypatch.setattr(vna_scan_peter, "_fit_circle", fail_fit)
    frequencies = np.linspace(6.9e6, 7.1e6, 4)
    gamma = np.exp(1j * np.linspace(-1, 1, 4))

    assert vna_scan_peter._resolved_circle(frequencies, gamma, 0) is None
    assert "Could not fit resonance circle" in caplog.text


@pytest.mark.parametrize("initial_points", [4, 12])
def test_good_scan_tracks_with_four_point_target(monkeypatch, initial_points):
    source = _TrackingSource()

    def measure(frequencies):
        phase = 2 * np.arctan(2 * (frequencies - 7e6) / 100e3)
        return 0.4 + 0.5 * np.exp(1j * (np.pi + phase))

    monkeypatch.setattr(source, "measure", measure)
    scanner = ResonanceScanner(source, pts=initial_points)
    scanner._state = ScanState.GOOD_SCAN
    scanner._f_res = 7e6
    scanner._tau_best = 0.0
    scanner._bint_last = 100e3
    scanner._narrow_around(7e6, 100e3)
    if initial_points == 12:
        assert len(scanner.step().grid) > 10
        scanner.set_points(4)
    for _ in range(3):
        result = scanner.step()
        assert result.state_after == ScanState.GOOD_SCAN
        assert result.circle_ok
        assert 4 <= len(result.grid) <= 6
        assert result.bint_est == pytest.approx(100e3)


def test_good_scan_aligns_shifted_grids_without_extrapolation(
    good_scanner, monkeypatch
):
    scanner, grid, cfg = good_scanner

    def signal(frequencies):
        return 0.2 + 0.3j + (frequencies - 7e6) * (1e-5 + 2e-5j)

    current = signal(grid)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, current))
    scanner.step()

    old_end = grid[-1]
    grid = np.linspace(grid[0] + 100, grid[-1] + 100, 17)
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.0001)
    noise = 0.04 + 0.02j
    current = signal(grid) + noise
    result = scanner.step()

    expected = signal(grid) + noise
    expected[grid <= old_end] = signal(grid[grid <= old_end]) + noise / 2
    np.testing.assert_allclose(result.gamma, expected)
    np.testing.assert_array_equal(result.grid, grid)
    assert result.averaged_sweeps == 2


def test_good_scan_averages_endpoints_despite_roundoff(
    good_scanner, monkeypatch
):
    scanner, grid, cfg = good_scanner
    current = np.full(len(grid), 0.1 + 0.1j)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, current))
    scanner.step()
    grid = grid + 2e-9
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.0001)
    current = np.full(len(grid), 0.3 + 0.1j)

    result = scanner.step()

    np.testing.assert_allclose(result.gamma, 0.2 + 0.1j)
    assert result.averaged_sweeps == 2


def test_good_scan_reacts_to_raw_drift_and_resets_averaging(
    good_scanner, monkeypatch
):
    scanner, grid, cfg = good_scanner
    current = np.full(len(grid), 0.1 + 0.1j)
    monkeypatch.setattr(scanner, "_measure", lambda: (cfg, grid, current))
    monkeypatch.setattr(
        vna_scan_peter, "_detect",
        lambda _, gamma: 7e6 + (gamma[0].real - 0.1) * 100000,
    )
    for _ in range(200):
        result = scanner.step()
    assert result.averaged_sweeps == 200

    current = np.full(len(grid), 0.12 + 0.1j)
    result = scanner.step()
    np.testing.assert_allclose(result.gamma, current)
    assert result.averaged_sweeps == 1
    assert result.f_res - 7e6 == pytest.approx(2000, abs=1e-8)
    assert (scanner._f_lo + scanner._f_hi) / 2 - 7e6 == pytest.approx(
        2000, abs=1e-8
    )

    grid = grid + 2000
    cfg = SweepConfig(1, len(grid), [grid[0]], [grid[-1]], 1.0001)
    current = np.full(len(grid), 0.1201 + 0.1j)
    result = scanner.step()
    assert result.averaged_sweeps == 2
    assert result.f_res - 7e6 == pytest.approx(2005, abs=1e-8)
    assert (scanner._f_lo + scanner._f_hi) / 2 - 7e6 == pytest.approx(
        2000.5, abs=1e-8
    )

    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: None)
    assert scanner.step().state_after == ScanState.INITIAL_SCAN
    scanner._state = ScanState.GOOD_SCAN
    scanner._tau_best = 0.0
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7002010.0)
    current = np.full(len(grid), 0.14 + 0.1j)
    np.testing.assert_allclose(scanner.step().gamma, current)


@pytest.mark.parametrize("avg", [None, 3])
def test_hardware_scan_uses_default_or_configured_averaging(monkeypatch, avg):
    vna = SimpleNamespace(
        datapoints=9,
        sweep_points_max=101,
        sweep_max_freq_hz=60e6,
        setSweep=Mock(),
    )
    current = 0.1 + 0.1j
    vna.readValues = Mock(side_effect=lambda _: [current] * vna.datapoints)
    app = SimpleNamespace(vna=vna)
    if avg is None:
        scanner = NanoVnaResonanceScanner(app, 6.9e6, 7.1e6, 1.001)
        count = 1
    else:
        scanner = NanoVnaResonanceScanner(
            app, 6.9e6, 7.1e6, 1.001, avg=avg
        )
        count = avg
    scanner._state = ScanState.GOOD_SCAN
    scanner._tau_best = 0.0
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7e6)
    monkeypatch.setattr(vna_scan_peter, "_circle_feasible", lambda _: True)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: 5000.0)
    samples = []

    for index in range(4):
        current = (index + 1) * 0.1 + 0.1j
        samples.append(current)
        result = scanner.step()
        np.testing.assert_allclose(
            result.gamma, np.mean(samples[-count:])
        )
        assert result.averaged_sweeps == min(index + 1, count)


def test_scanner_rejects_nonpositive_averaging():
    with pytest.raises(ValueError, match="avg must be at least 1"):
        ResonanceScanner(_TrackingSource(), avg=0)
