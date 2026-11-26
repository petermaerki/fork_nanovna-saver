"""Regression tests for the live resonance display."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from matplotlib.backend_bases import ResizeEvent
from matplotlib.colors import to_rgba
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QLineEdit,
    QTabWidget,
    QWidget,
)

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
@pytest.mark.parametrize(
    ("state", "color"),
    [
        (ScanState.INITIAL_SCAN, "#e63946"),
        (ScanState.ZOOM_SCAN, "#ff9900"),
        (ScanState.GOOD_SCAN, "#00aa00"),
    ],
)
def test_canvas_update_and_clear(canvas, circle_ok, state, color):
    frequencies = np.linspace(6.9e6, 7.1e6, 31)
    phase = 2 * np.arctan(2 * (frequencies - 7e6) / 50e3)
    result = ScanResult(
        state_before=ScanState.ZOOM_SCAN,
        state_after=state,
        cfg=SweepConfig(1, 31, [6.9e6], [7.1e6], 1.001),
        grid=frequencies,
        gamma=0.4 + 0.5 * np.exp(1j * (np.pi + phase)),
        f_res=7e6,
        tau_s=0.0 if circle_ok else None,
        bint_est=50e3 if circle_ok else None,
        circle_ok=circle_ok,
    )

    canvas.clear()
    for width, height in ((640, 480), (1100, 700), (480, 400)):
        canvas._fig.set_size_inches(
            width / canvas._fig.dpi, height / canvas._fig.dpi
        )
        canvas.update_plot(result)
        canvas._canvas.draw()
        assert len(canvas._ax_smith.collections) == 1
        assert len(canvas._ax_swr.collections) == 1
        assert not canvas._ax_smith.patches
        assert len(canvas._ax_info.texts) == int(circle_ok)
        assert not canvas._ax_smith.get_title()
        assert not canvas._ax_info.axison
        if circle_ok:
            text = canvas._ax_info.texts[0].get_text()
            assert "f_res" in text
            assert "Bint" in text
            assert "Q" in text
            assert "\n" not in text
            circle = canvas._ax_smith.lines[-2]
            assert to_rgba(circle.get_color()) == to_rgba(color)
            assert np.allclose(
                [circle.get_xdata()[0], circle.get_ydata()[0]],
                [circle.get_xdata()[-1], circle.get_ydata()[-1]],
            )
            assert to_rgba(canvas._ax_swr.lines[-2].get_color()) == to_rgba(
                color
            )
            renderer = canvas._canvas.get_renderer()
            bounds = canvas._ax_info.texts[0].get_window_extent(renderer)
            available = canvas._ax_info.get_window_extent(renderer)
            assert 0.95 <= bounds.width / available.width <= 1
            assert bounds.x0 >= canvas._fig.bbox.x0
            assert bounds.x1 <= canvas._fig.bbox.x1
            assert bounds.y1 <= canvas._fig.bbox.y1
            assert canvas._fig.bbox.y1 - bounds.y1 <= 12
            for ax in (canvas._ax_smith, canvas._ax_swr):
                assert 0 < bounds.y0 - ax.get_window_extent(renderer).y1 <= 12
            info_text = canvas._ax_info.texts[0]
            size = info_text.get_fontsize()
            info_text.set_fontsize(size + 0.5)
            assert info_text.get_window_extent(renderer).width > available.width
            info_text.set_fontsize(size)
        else:
            assert to_rgba(canvas._ax_swr.lines[-1].get_color()) == to_rgba(
                color
            )

    canvas.clear()
    canvas._canvas.draw()
    assert not canvas._ax_info.texts
    assert not canvas._ax_smith.collections
    assert not canvas._ax_swr.collections
    assert not canvas._ax_smith.get_title()
    assert canvas._ax_swr.texts[0].get_text() == "search resonance not active"

    canvas.update_plot(result)
    canvas._canvas.draw()
    if circle_ok:
        previous_size = canvas._ax_info.texts[0].get_fontsize()
        canvas._fig.set_size_inches(11, 7)
        canvas._canvas.callbacks.process(
            "resize_event", ResizeEvent("resize_event", canvas._canvas)
        )
        canvas._canvas.draw()
        assert canvas._ax_info.texts[0].get_fontsize() > previous_size
        renderer = canvas._canvas.get_renderer()
        bounds = canvas._ax_info.texts[0].get_window_extent(renderer)
        available = canvas._ax_info.get_window_extent(renderer)
        assert 0.95 <= bounds.width / available.width <= 1
        assert bounds.y1 <= canvas._fig.bbox.y1
        for ax in (canvas._ax_smith, canvas._ax_swr):
            assert 0 < bounds.y0 - ax.get_window_extent(renderer).y1 <= 12


def test_search_resonance_selects_tab_only_when_enabled(canvas, monkeypatch):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    thread = Mock()
    monkeypatch.setattr(
        import_module("NanoVNASaver.NanoVNASaver"),
        "ResonanceScanThread",
        Mock(return_value=thread),
    )
    tabs = QTabWidget()
    charts = QWidget()
    tabs.addTab(charts, "Charts")
    tabs.addTab(canvas, "Resonance")
    checkbox = QCheckBox()
    window = SimpleNamespace(
        worker=Mock(isRunning=Mock(return_value=False)),
        vna=Mock(connected=Mock(return_value=True)),
        inp_resonance_f_min_hz=QLineEdit("1500000"),
        inp_resonance_f_max_hz=QLineEdit("60000000"),
        inp_resonance_step_ratio=QLineEdit("1.0679"),
        chk_search_resonance=checkbox,
        lbl_resonance_state=QLabel(),
        resonance_canvas=canvas,
        charts_tabs=tabs,
        _resonance_scan_thread=None,
        _on_resonance_step=Mock(),
    )
    checkbox.toggled.connect(
        lambda checked: NanoVNASaver._on_search_resonance_toggled(window, checked)
    )

    checkbox.setChecked(True)
    assert tabs.currentWidget() is canvas
    thread.start.assert_called_once()

    tabs.setCurrentWidget(charts)
    checkbox.setChecked(False)
    assert tabs.currentWidget() is charts
    thread.stop.assert_called_once()
    thread.wait.assert_called_once()
    canvas.setParent(None)
