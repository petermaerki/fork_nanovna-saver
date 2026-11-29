"""NanoVNA hardware adapter and QThread runner for the resonance scanner."""
from __future__ import annotations

import logging
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QThread, Signal

from .serial_log import SERIAL_LOG
from .utils import SweepConfig
from .utils import grid as _compute_grid
from .vna_scan_peter import (
    GOOD_PTS_MAX,
    GOOD_PTS_MIN,
    DataSource,
    ResonanceScanner,
    ScanResult,
    ScanState,
)

if TYPE_CHECKING:
    from ..NanoVNASaver import NanoVNASaver

logger = logging.getLogger(__name__)

_RETRIES = 5
_STEP_RATIO_REDUCTION = 0.01
_MIN_STEP_RATIO_AFTER_FAILURES = 1.02


def _vna_grid(cfg: SweepConfig) -> np.ndarray:
    return np.concatenate([
        np.linspace(start, stop, cfg.points_per_segment)
        for start, stop in zip(cfg.segment_starts, cfg.segment_stops)
    ])


class NanoVnaDataSource(DataSource):
    """DataSource backed by a live NanoVNA via the serial interface."""

    def __init__(self, app: "NanoVNASaver") -> None:
        self._app = app

    @property
    def f_min_hz(self) -> float:
        return 50_000.0

    @property
    def f_max_hz(self) -> float:
        freq = self._app.vna.sweep_max_freq_hz
        return float(freq) if freq else 30_000_000.0

    def measure(self, freqs_hz: np.ndarray) -> np.ndarray:
        raise NotImplementedError("Use measure_segmented")

    def measure_segmented(self, cfg: SweepConfig) -> np.ndarray:
        """Sweep each segment on the hardware; return concatenated gamma array.

        Sets vna.datapoints = cfg.points_per_segment so the hardware returns
        exactly the frequencies in the computed grid (start → stop per segment).
        """
        SERIAL_LOG.comment("measure_segmented()")
        vna = self._app.vna
        if vna.datapoints != cfg.points_per_segment:
            vna.datapoints = cfg.points_per_segment

        parts: list[np.ndarray] = []
        for start_hz, stop_hz in zip(cfg.segment_starts, cfg.segment_stops):
            SERIAL_LOG.comment(f"vna.setSweep({start_hz=}, {stop_hz=}, {vna.datapoints=})")
            vna.setSweep(int(start_hz), int(stop_hz))
            vals: list[complex] = []
            for attempt in range(_RETRIES):
                SERIAL_LOG.comment(f"vna.readValues({attempt=})")
                vals = vna.readValues("data 0")
                if len(vals) == cfg.points_per_segment:
                    break
                logger.warning(
                    "measure_segmented: got %d values, expected %d (attempt %d)",
                    len(vals), cfg.points_per_segment, attempt + 1,
                )
            else:
                raise OSError("Failed to read valid segment from VNA")
            parts.append(np.array(vals))
        return np.concatenate(parts)


class NanoVnaResonanceScanner(ResonanceScanner):
    """Hardware scanner that retries failed searches with a denser initial scan."""

    def __init__(
        self,
        app: "NanoVNASaver",
        f_min_hz: float,
        f_max_hz: float,
        step_ratio: float,
        avg: int = 1,
        pts: int | None = None,
    ) -> None:
        # Must be set before super().__init__() because that calls _reset()
        self._app = app
        self._f_min_user = f_min_hz
        self._f_max_user = f_max_hz
        self._step_ratio_user = step_ratio
        self._failed_searches = 0
        super().__init__(NanoVnaDataSource(app), avg=avg, pts=pts)

    def _reset(self) -> None:
        super()._reset()
        self._f_lo = max(self._f_min_user, self._source.f_min_hz)
        self._f_hi = min(self._f_max_user, self._source.f_max_hz)
        self._step_ratio = self._step_ratio_user
        if self._step_ratio_user > _MIN_STEP_RATIO_AFTER_FAILURES:
            self._step_ratio = max(
                _MIN_STEP_RATIO_AFTER_FAILURES,
                self._step_ratio_user
                - _STEP_RATIO_REDUCTION * self._failed_searches,
            )

    def step(self) -> ScanResult:
        result = super().step()
        if result.state_after == ScanState.GOOD_SCAN:
            self._failed_searches = 0
        elif (
            result.state_before == ScanState.INITIAL_SCAN
            and result.state_after == ScanState.INITIAL_SCAN
        ) or (
            result.state_before == ScanState.ZOOM_SCAN
            and result.state_after == ScanState.INITIAL_SCAN
        ):
            self._failed_searches += 1
        return result

    def _measure(self) -> tuple[SweepConfig, np.ndarray, np.ndarray]:
        """Optimize against device capacity, not the previous segment size."""
        SERIAL_LOG.comment("NanoVnaResonanceScanner._measure()")
        max_pts = self._app.vna.sweep_points_max
        cfg = _compute_grid(
            self._f_lo,
            self._f_hi,
            self._step_ratio,
            max_pts_per_segment=max_pts,
        )
        grid = _vna_grid(cfg)
        gamma = self._source.measure_segmented(cfg)
        return cfg, grid, gamma


class ResonanceScanThread(QThread):
    """Background thread running the resonance scanner state machine.

    Notifies the UI when a new result is available, replacing pending results
    with newer measurements while the UI is busy.
    Averaging and point-target changes are applied before the next scan step.
    """

    step_done = Signal(object)   # payload: this thread
    scan_error = Signal(str)

    def __init__(
        self,
        app: "NanoVNASaver",
        f_min_hz: float,
        f_max_hz: float,
        step_ratio: float,
        avg: int = 1,
        pts: int | None = None,
    ) -> None:
        super().__init__()
        self._app = app
        self._f_min_hz = f_min_hz
        self._f_max_hz = f_max_hz
        self._step_ratio = step_ratio
        self._avg = avg
        self._pts = pts
        self._stop = False
        self._result_lock = Lock()
        self._latest_result: ScanResult | None = None
        self._first_good_at: float | None = None

    def stop(self) -> None:
        self._stop = True

    def set_averaging(self, avg: int) -> None:
        if avg < 1:
            raise ValueError("avg must be at least 1")
        self._avg = avg

    def set_points(self, pts: int) -> None:
        if not GOOD_PTS_MIN <= pts <= GOOD_PTS_MAX:
            raise ValueError(f"pts must be between {GOOD_PTS_MIN} and {GOOD_PTS_MAX}")
        self._pts = pts

    def take_latest_result(self) -> tuple[ScanResult | None, float | None]:
        with self._result_lock:
            result = self._latest_result
            self._latest_result = None
            return result, self._first_good_at

    def _publish_result(self, result: ScanResult) -> None:
        with self._result_lock:
            notify = self._latest_result is None
            self._latest_result = result
            if (
                result.state_after == ScanState.GOOD_SCAN
                and self._first_good_at is None
            ):
                self._first_good_at = monotonic()
        if notify:
            self.step_done.emit(self)

    def run(self) -> None:
        scanner = NanoVnaResonanceScanner(
            self._app, self._f_min_hz, self._f_max_hz, self._step_ratio,
            avg=self._avg, pts=self._pts,
        )
        step = 0
        while not self._stop:
            step += 1
            try:
                scanner.set_averaging(self._avg)
                if self._pts is not None:
                    scanner.set_points(self._pts)
                SERIAL_LOG.comment(f"scanner.step({step=})")
                result: ScanResult = scanner.step()
            except Exception as exc:  # pylint: disable=broad-except
                logger.exception("Resonance scan error: %s", exc)
                self.scan_error.emit(str(exc))
                break
            self._publish_result(result)
            # good_scan: keep looping – scanner re-centres around drifting resonance
            # resonance_lost (→ initial_scan after step 1): scanner retries automatically
        logger.info("ResonanceScanThread finished after %d steps", step)
