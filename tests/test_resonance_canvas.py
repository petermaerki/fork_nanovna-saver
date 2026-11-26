"""Regression tests for the live resonance display."""

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from NanoVNASaver.vna_resonance.resonance_canvas import ResonanceCanvas
from NanoVNASaver.vna_resonance.utils import SweepConfig
from NanoVNASaver.vna_resonance.vna_scan_peter import ScanResult, ScanState


@pytest.fixture
def canvas(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    widget = ResonanceCanvas()
    yield widget
    widget.close()
    app.processEvents()


@pytest.mark.parametrize("circle_ok", [False, True])
def test_canvas_update_and_clear(canvas, circle_ok):
    frequencies = np.linspace(6.9e6, 7.1e6, 31)
    phase = 2 * np.arctan(2 * (frequencies - 7e6) / 50e3)
    result = ScanResult(
        state_before=ScanState.ZOOM_SCAN,
        state_after=ScanState.GOOD_SCAN if circle_ok else ScanState.ZOOM_SCAN,
        cfg=SweepConfig(1, 31, [6.9e6], [7.1e6], 1.001),
        grid=frequencies,
        gamma=0.4 + 0.5 * np.exp(1j * (np.pi + phase)),
        f_res=7e6,
        tau_s=0.0 if circle_ok else None,
        bint_est=50e3 if circle_ok else None,
        circle_ok=circle_ok,
    )

    canvas.clear()
    for _ in range(2):
        canvas.update_plot(result)
        canvas._canvas.draw()
        assert len(canvas._ax_smith.collections) == 1
        assert len(canvas._ax_swr.collections) == 1
        assert len(canvas._ax_info.texts) == int(circle_ok)
        assert not canvas._ax_info.axison
        if circle_ok:
            text = canvas._ax_info.texts[0].get_text()
            assert "f_res" in text
            assert "Bint" in text
            assert "Q" in text

    canvas.clear()
    canvas._canvas.draw()
    assert not canvas._ax_info.texts
    assert not canvas._ax_smith.collections
    assert not canvas._ax_swr.collections
    assert canvas._ax_swr.texts[0].get_text() == "search resonance not active"

    canvas.update_plot(result)
    canvas._canvas.draw()
