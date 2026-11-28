"""Regression tests for the live resonance display."""

from importlib import import_module
from types import MethodType, SimpleNamespace
from unittest.mock import Mock, call
from xml.etree import ElementTree

import matplotlib
import numpy as np
import pytest
from matplotlib.backend_bases import ResizeEvent
from matplotlib.colors import to_rgba
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from NanoVNASaver.vna_resonance import vna_scan_peter
from NanoVNASaver.vna_resonance.resonance_canvas import ResonanceCanvas
from NanoVNASaver.vna_resonance.utils import SweepConfig
from NanoVNASaver.vna_resonance.vna_scan_peter import (
    ResonanceScanner,
    ScanResult,
    ScanState,
)


@pytest.fixture
def canvas(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(vna_scan_peter, "debug_save_search_svg", False)
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    widget = ResonanceCanvas()
    yield widget
    widget.close()
    app.processEvents()


def test_main_window_omits_manual_swr_zoom_controls(canvas, monkeypatch):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    monkeypatch.setattr(NanoVNASaver, "auto_connect", lambda _: None)
    window = NanoVNASaver()
    labels = [label.text() for label in window.findChildren(QLabel)]
    buttons = [button.text() for button in window.findChildren(QPushButton)]
    groups = [group.title() for group in window.findChildren(QGroupBox)]

    assert "Zoom range +/- Hz:" not in labels
    assert "Zoom segments:" not in labels
    assert "Optional: Sweep Zoom to min SWR" not in buttons
    assert "Track Resonance" in groups
    assert "Full Scan  and Save .s1p" in groups
    track_box = next(
        group for group in window.findChildren(QGroupBox)
        if group.title() == "Track Resonance"
    )
    state_row = track_box.layout().itemAt(3).layout()
    assert state_row.indexOf(window.lbl_resonance_tau) > state_row.indexOf(
        window.lbl_resonance_state
    ) >= 0
    assert window.lbl_resonance_tau.text() == "—"
    search_row = track_box.layout().itemAt(0).layout()
    assert search_row.indexOf(window.inp_resonance_refresh_ms) > search_row.indexOf(
        window.chk_fast_vna
    ) >= 0
    assert window.inp_resonance_refresh_ms.value() == 0
    window.deleteLater()


@pytest.mark.parametrize("fast", [False, True])
def test_fast_vna_setting_is_applied_after_connect(canvas, monkeypatch, fast):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    monkeypatch.setattr(NanoVNASaver, "auto_connect", lambda _: None)
    window = NanoVNASaver()
    window.chk_fast_vna.setChecked(fast)
    window.vna.set_fast_mode = Mock()

    window.serial_control.connected.emit(True)
    window.vna.set_fast_mode.assert_called_once_with(fast)
    window.serial_control.connected.emit(False)
    window.vna.set_fast_mode.assert_called_once()
    window.deleteLater()


@pytest.mark.parametrize("circle_ok", [False, True])
@pytest.mark.parametrize("rotation", [0.0, 0.7])
@pytest.mark.parametrize(
    ("state", "color"),
    [
        (ScanState.INITIAL_SCAN, "#e63946"),
        (ScanState.ZOOM_SCAN, "#ff9900"),
        (ScanState.GOOD_SCAN, "#00aa00"),
    ],
)
def test_canvas_update_and_clear(canvas, circle_ok, rotation, state, color):
    frequencies = np.linspace(6.9e6, 7.1e6, 31)
    phase = 2 * np.arctan(2 * (frequencies - 7e6) / 50e3)
    result = ScanResult(
        state_before=ScanState.ZOOM_SCAN,
        state_after=state,
        cfg=SweepConfig(1, 31, [6.9e6], [7.1e6], 1.001),
        grid=frequencies,
        gamma=(0.4 + 0.5 * np.exp(1j * (np.pi + phase))) * np.exp(1j * rotation),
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
            assert text == "f 7.000000 MHz   Bint 50.000 kHz   Q 140"
            assert to_rgba(canvas._ax_info.texts[0].get_color()) == to_rgba("black")
            assert "\n" not in text
            circle = canvas._ax_smith.lines[-4]
            assert to_rgba(circle.get_color()) == to_rgba(color)
            assert np.allclose(
                [circle.get_xdata()[0], circle.get_ydata()[0]],
                [circle.get_xdata()[-1], circle.get_ydata()[-1]],
            )
            assert to_rgba(canvas._ax_swr.lines[-2].get_color()) == to_rgba(
                color
            )
            shaft, head_a, head_b = canvas._ax_smith.lines[-3:]
            tip = np.array([shaft.get_xdata()[-1], shaft.get_ydata()[-1]])
            center = 0.4 * np.exp(1j * rotation)
            assert abs(complex(*tip)) < abs(
                complex(shaft.get_xdata()[0], shaft.get_ydata()[0])
            )
            assert abs(complex(*tip) - center) == pytest.approx(0.5)
            for head in (head_a, head_b):
                assert to_rgba(head.get_color()) == to_rgba(shaft.get_color())
                assert [head.get_xdata()[-1], head.get_ydata()[-1]] == pytest.approx(tip)
            base_a = np.array([head_a.get_xdata()[0], head_a.get_ydata()[0]])
            base_b = np.array([head_b.get_xdata()[0], head_b.get_ydata()[0]])
            direction = tip - np.array([center.real, center.imag])
            assert (base_a + base_b) / 2 == pytest.approx(tip - 0.25 * direction)
            assert np.dot(base_a - base_b, direction) == pytest.approx(0, abs=1e-12)
            renderer = canvas._canvas.get_renderer()
            bounds = canvas._ax_info.texts[0].get_window_extent(renderer)
            available = canvas._ax_info.get_window_extent(renderer)
            assert 0.95 <= bounds.width / available.width <= 1
            assert bounds.x0 >= canvas._fig.bbox.x0
            assert bounds.x1 <= canvas._fig.bbox.x1
            assert bounds.y1 <= canvas._fig.bbox.y1
            assert 0 <= bounds.y0 - canvas._fig.bbox.y0 <= 8
            for ax in (canvas._ax_tuning, canvas._ax_resistance):
                for tick in ax.get_xticklabels():
                    gap = tick.get_window_extent(renderer).y0 - bounds.y1
                    assert 0 < gap <= 12 * canvas._canvas.devicePixelRatioF()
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
        assert 0 <= bounds.y0 - canvas._fig.bbox.y0 <= 8
        for ax in (canvas._ax_tuning, canvas._ax_resistance):
            for tick in ax.get_xticklabels():
                gap = tick.get_window_extent(renderer).y0 - bounds.y1
                assert 0 < gap <= 12 * canvas._canvas.devicePixelRatioF()


@pytest.mark.parametrize("offset", [-10_000, 0, 10_000, 40_000])
def test_tuning_bar_tracks_resonance_from_target(canvas, offset):
    canvas.update_plot(_swr_result(f_res=14.1e6 + offset))
    canvas._canvas.draw()

    bar = canvas._ax_tuning.patches[0]
    assert bar.get_x() == 14.1e6
    assert bar.get_width() == pytest.approx(offset, abs=1e-6)
    assert canvas._ax_tuning.get_xlim() == pytest.approx(
        (14.1e6 - 25_000, 14.1e6 + 25_000)
    )
    smith = canvas._ax_smith.get_position()
    tuning = canvas._ax_tuning.get_position()
    assert tuning.x1 == pytest.approx(canvas._gs.right)
    assert tuning.y1 < smith.y0
    for width, height in ((640, 480), (1100, 700), (480, 400)):
        canvas._fig.set_size_inches(
            width / canvas._fig.dpi, height / canvas._fig.dpi
        )
        canvas._canvas.callbacks.process(
            "resize_event", ResizeEvent("resize_event", canvas._canvas)
        )
        canvas._canvas.draw()
        renderer = canvas._canvas.get_renderer()
        smith_bounds = canvas._ax_smith.get_window_extent(renderer)
        title_bounds = canvas._ax_tuning.title.get_window_extent(renderer)
        assert title_bounds.y1 < smith_bounds.y0
        swr_label = canvas._ax_swr.xaxis.label.get_window_extent(renderer)
        assert title_bounds.y1 + 4 <= swr_label.y0
        for tick in canvas._ax_tuning.get_xticklabels():
            bounds = tick.get_window_extent(renderer)
            assert bounds.y0 >= canvas._fig.bbox.y0
            assert bounds.x0 >= canvas._fig.bbox.x0
            assert bounds.x1 <= canvas._fig.bbox.x1
        resistance = canvas._ax_resistance
        resistance_position = resistance.get_position()
        tuning_position = canvas._ax_tuning.get_position()
        assert resistance_position.x1 < tuning_position.x0
        assert resistance_position.y0 == pytest.approx(tuning_position.y0)
        assert resistance_position.height == pytest.approx(tuning_position.height)
        assert resistance_position.x0 == pytest.approx(canvas._gs.left)
        assert tuning_position.x1 == pytest.approx(canvas._gs.right)
        assert resistance_position.width == pytest.approx(tuning_position.width)
        assert (
            tuning_position.x0 - resistance_position.x1
        ) * canvas._fig.bbox.width == pytest.approx(
            16 * canvas._canvas.devicePixelRatioF()
        )
        for tick in resistance.get_xticklabels():
            assert tick.get_window_extent(renderer).y0 >= canvas._fig.bbox.y0

    previous_xlim = canvas._ax_swr.get_xlim()
    canvas.set_frequency_target(14.1e6 + 5_000)
    assert canvas._ax_tuning.patches[0].get_width() == pytest.approx(
        offset - 5_000, abs=1e-6
    )
    assert canvas._ax_swr.get_xlim() == previous_xlim

    canvas.clear()
    assert not canvas._ax_tuning.patches
    assert not canvas._ax_tuning.axison
    assert not canvas._ax_resistance.patches
    assert not canvas._ax_resistance.axison
    canvas.set_frequency_target(7e6)
    assert not canvas._ax_tuning.patches
    canvas.update_plot(_swr_result(state_after=ScanState.ZOOM_SCAN))
    assert canvas._ax_tuning.patches
    result = _swr_result()
    result.circle_ok = False
    canvas.update_plot(result)
    assert not canvas._ax_tuning.patches
    assert not canvas._ax_tuning.axison
    assert not canvas._ax_resistance.patches
    assert not canvas._ax_resistance.axison


@pytest.mark.parametrize("resistance", [30, 40, 50, 60, 70])
def test_resistance_bar_uses_corrected_measurement_at_resonance(canvas, resistance):
    result = _swr_result()
    phase = 2 * np.arctan(2 * (result.grid - 7e6) / 50e3)
    gamma_res = (resistance - 50) / (resistance + 50)
    radius = 0.4 - gamma_res
    result.tau_s = 30e-9
    result.gamma = (
        0.4 + radius * np.exp(1j * (np.pi + phase))
    ) * np.exp(-1j * 4 * np.pi * result.grid * result.tau_s)

    canvas.update_plot(result)
    bar = canvas._ax_resistance.patches[0]
    assert bar.get_x() == 50
    assert bar.get_width() == pytest.approx(resistance - 50, abs=1e-6)
    assert to_rgba(bar.get_facecolor()) == to_rgba("#ff9900")
    assert canvas._ax_resistance.get_xlim() == (40, 60)
    assert f"{resistance:.1f} Ohm" in canvas._ax_resistance.get_title()

    canvas.set_frequency_target(14.1e6)
    assert canvas._ax_resistance.patches[0].get_width() == pytest.approx(
        resistance - 50, abs=1e-6
    )


def test_resistance_bar_interpolates_complex_measurements(canvas, monkeypatch):
    module = import_module("NanoVNASaver.vna_resonance.resonance_canvas")
    monkeypatch.setattr(module, "_compute_fres_bint", lambda *_: (7e6, 50e3))
    result = _swr_result()
    result.grid = np.array([6.99e6, 7.01e6])
    result.gamma = np.array([-0.25 + 0j, 1 / 6 + 0j])

    canvas._draw_resistance_bar(result)
    assert canvas._ax_resistance.patches[0].get_width() == pytest.approx(-4)

    result.gamma[:] = 1
    canvas._draw_resistance_bar(result)
    assert not canvas._ax_resistance.patches
    assert canvas._ax_resistance.texts[0].get_text() == "R_res unavailable"


@pytest.mark.parametrize("circle_ok", [False, True])
def test_controls_immediately_precede_diagrams(canvas, circle_ok):
    boxes = []
    for title, rows in (("Track Resonance", 4), ("Full Scan", 5)):
        box = QGroupBox(title)
        box_layout = QVBoxLayout(box)
        for _ in range(rows):
            box_layout.addWidget(QLineEdit())
        canvas.controls_layout.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        boxes.append(box)
    canvas.controls_layout.addStretch()
    canvas.show()
    result = _swr_result()
    result.circle_ok = circle_ok
    for width, height in ((900, 800), (640, 600)):
        canvas.resize(width, height)
        QApplication.processEvents()
        canvas.update_plot(result)
        canvas._canvas.draw()
        control_bottom = max(box.geometry().bottom() for box in boxes)
        assert 0 < canvas._canvas.y() - control_bottom <= 3
        renderer = canvas._canvas.get_renderer()
        diagram_top = canvas._ax_smith.get_window_extent(renderer).y1
        assert 0 <= canvas._fig.bbox.y1 - diagram_top <= 8


def test_swr_fills_remaining_height_while_smith_stays_circular(canvas):
    for width, height in ((640, 900), (1100, 400)):
        canvas._fig.set_size_inches(
            width / canvas._fig.dpi, height / canvas._fig.dpi
        )
        canvas.update_plot(_swr_result())
        canvas._canvas.draw()
        renderer = canvas._canvas.get_renderer()
        swr = canvas._ax_swr.get_window_extent(renderer)
        smith = canvas._ax_smith.get_window_extent(renderer)
        available_height = height * (canvas._gs.top - canvas._gs.bottom)
        assert swr.height == pytest.approx(available_height)
        assert abs(swr.height - swr.width) > 20
        assert smith.height == pytest.approx(smith.width)


def test_target_field_updates_bar_and_reports_invalid_input(canvas, monkeypatch):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    warning = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    field = QLineEdit("7005000")
    window = SimpleNamespace(
        inp_resonance_f_set_hz=field, resonance_canvas=canvas
    )
    canvas.update_plot(_swr_result())
    field.editingFinished.connect(
        lambda: main_window.NanoVNASaver._on_resonance_target_changed(window)
    )
    field.editingFinished.emit()
    assert canvas._ax_tuning.patches[0].get_width() == pytest.approx(-5_000)
    for invalid in ("abc", "0", "-1", "nan", "inf"):
        field.setText(invalid)
        field.editingFinished.emit()
        assert canvas._ax_tuning.patches[0].get_width() == pytest.approx(-5_000)
    assert warning.call_count == 5


def test_search_selects_tab_and_times_first_good_from_each_click(canvas, monkeypatch):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    thread = Mock()
    thread_factory = Mock(return_value=thread)
    clock = [100.0]
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    monkeypatch.setattr(main_window, "monotonic", lambda: clock[0])

    def create_thread(*args, **kwargs):
        clock[0] += 0.1
        return thread

    thread_factory.side_effect = create_thread
    monkeypatch.setattr(
        import_module("NanoVNASaver.NanoVNASaver"),
        "ResonanceScanThread",
        thread_factory,
    )
    tabs = QTabWidget()
    charts = QWidget()
    tabs.addTab(charts, "Charts")
    tabs.addTab(canvas, "Magnetic Loop")
    checkbox = QCheckBox()
    window = SimpleNamespace(
        worker=Mock(isRunning=Mock(return_value=False)),
        vna=Mock(connected=Mock(return_value=True)),
        inp_resonance_f_min_hz=QLineEdit("1500000"),
        inp_resonance_f_max_hz=QLineEdit("30000000"),
        inp_resonance_step_ratio=QLineEdit("1.0679"),
        inp_resonance_avg=QLineEdit("7"),
        inp_resonance_pts=Mock(value=Mock(return_value=12)),
        chk_search_resonance=checkbox,
        lbl_resonance_state=QLabel(),
        lbl_resonance_tau=QLabel("—"),
        resonance_canvas=canvas,
        charts_tabs=tabs,
        _resonance_scan_thread=None,
        _on_resonance_step=Mock(),
        _on_resonance_step_ready=Mock(),
        saveData=Mock(),
        dataUpdated=Mock(side_effect=lambda: clock.__setitem__(0, clock[0] + 0.02)),
        sweep_control=Mock(),
    )
    window._read_resonance_avg = MethodType(
        NanoVNASaver._read_resonance_avg, window
    )
    checkbox.toggled.connect(
        lambda checked: NanoVNASaver._on_search_resonance_toggled(window, checked)
    )

    checkbox.setChecked(True)
    assert tabs.currentWidget() is canvas
    thread_factory.assert_called_once_with(
        window, 1500000.0, 60000000.0, 1.0679, avg=7, pts=12
    )
    thread.start.assert_called_once()
    assert window._resonance_search_started_at == 100.0
    assert window._resonance_time_to_good is None

    clock[0] = 100.15
    NanoVNASaver._on_resonance_step(
        window, _swr_result(state_after=ScanState.ZOOM_SCAN)
    )
    assert "time to good" not in window.lbl_resonance_state.text()
    assert window.lbl_resonance_tau.text() == "0.00 ns"
    clock[0] = 100.34
    NanoVNASaver._on_resonance_step(window, _swr_result())
    assert window.lbl_resonance_state.text() == (
        "good_scan 1seg 31pts (time to good 0.34 s)"
    )
    clock[0] = 110.0
    averaged = _swr_result()
    averaged.averaged_sweeps = 2
    averaged.tau_s = 30e-9
    NanoVNASaver._on_resonance_step(window, averaged)
    assert window.lbl_resonance_state.text() == (
        "good_scan 1seg 31pts avg=2 (time to good 0.34 s)"
    )
    saved_state = window.lbl_resonance_state.text()
    saved_style = window.lbl_resonance_state.styleSheet()
    saved_artists = [
        tuple(ax.get_children())
        for ax in (
            canvas._ax_smith, canvas._ax_swr, canvas._ax_info,
            canvas._ax_tuning, canvas._ax_resistance,
        )
    ]

    tabs.setCurrentWidget(charts)
    checkbox.setChecked(False)
    assert tabs.currentWidget() is charts
    thread.stop.assert_called_once()
    thread.wait.assert_called_once()
    assert window._resonance_search_started_at is None
    assert window._resonance_time_to_good is None
    assert window.lbl_resonance_state.text() == saved_state
    assert window.lbl_resonance_state.styleSheet() == saved_style
    assert window.lbl_resonance_tau.text() == "30.00 ns"
    assert canvas._last_result is averaged
    assert saved_artists == [
        tuple(ax.get_children())
        for ax in (
            canvas._ax_smith, canvas._ax_swr, canvas._ax_info,
            canvas._ax_tuning, canvas._ax_resistance,
        )
    ]

    clock[0] = 200.0
    window._last_good_refresh_at = 110.0
    checkbox.setChecked(True)
    assert window._resonance_time_to_good is None
    assert window._last_good_refresh_at is None
    clock[0] = 200.52
    restarted_result = _swr_result()
    NanoVNASaver._on_resonance_step(window, restarted_result)
    assert window.lbl_resonance_state.text().endswith("(time to good 0.52 s)")
    assert window.lbl_resonance_tau.text() == "0.00 ns"
    assert canvas._last_result is restarted_result
    checkbox.setChecked(False)
    canvas.setParent(None)


@pytest.mark.parametrize("avg", ["0", "abc"])
def test_search_resonance_reports_invalid_averaging(canvas, monkeypatch, avg):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    warning = Mock()
    thread_factory = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    monkeypatch.setattr(main_window, "ResonanceScanThread", thread_factory)
    window = SimpleNamespace(
        worker=Mock(isRunning=Mock(return_value=False)),
        vna=Mock(connected=Mock(return_value=True)),
        inp_resonance_f_min_hz=QLineEdit("1500000"),
        inp_resonance_f_max_hz=QLineEdit("60000000"),
        inp_resonance_step_ratio=QLineEdit("1.0679"),
        inp_resonance_avg=QLineEdit(avg),
        chk_search_resonance=Mock(),
    )
    window._read_resonance_avg = MethodType(
        main_window.NanoVNASaver._read_resonance_avg, window
    )

    main_window.NanoVNASaver._on_search_resonance_toggled(window, True)

    warning.assert_called_once()
    assert "positive integer" in warning.call_args.args[2]
    window.chk_search_resonance.setChecked.assert_called_once_with(False)
    thread_factory.assert_not_called()


def test_avg_field_updates_running_search_without_restarting(canvas, monkeypatch):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    warning = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    thread = Mock()
    field = QLineEdit("3")
    window = SimpleNamespace(
        inp_resonance_avg=field, _resonance_scan_thread=thread
    )
    window._read_resonance_avg = MethodType(
        main_window.NanoVNASaver._read_resonance_avg, window
    )
    field.editingFinished.connect(
        lambda: main_window.NanoVNASaver._on_resonance_avg_changed(window)
    )
    for avg in (3, 1, 20):
        field.setText(str(avg))
        field.editingFinished.emit()
        thread.set_averaging.assert_called_with(avg)
    for invalid in ("0", "abc"):
        field.setText(invalid)
        field.editingFinished.emit()
    assert thread.set_averaging.call_count == 3
    assert warning.call_count == 2
    thread.start.assert_not_called()
    thread.stop.assert_not_called()
    thread.wait.assert_not_called()


def test_resonance_thread_applies_live_averaging_between_steps(canvas, monkeypatch):
    worker = import_module("NanoVNASaver.vna_resonance.resonance_worker")
    thread = worker.ResonanceScanThread(SimpleNamespace(), 1.5e6, 60e6, 1.0679, avg=3)
    scanner = ResonanceScanner(
        SimpleNamespace(f_min_hz=1.5e6, f_max_hz=60e6), avg=3
    )
    results = []
    samples = iter((0.1, 0.3, 0.5))

    def step():
        result = _swr_result()
        gamma = np.full(len(result.grid), next(samples), dtype=complex)
        result.gamma, result.averaged_sweeps = scanner._average_good_sweeps(
            result.grid, gamma
        )
        if len(results) == 0:
            thread.set_averaging(1)
        elif len(results) == 1:
            thread.set_averaging(3)
        else:
            thread.stop()
        return result

    monkeypatch.setattr(scanner, "step", step)
    factory = Mock(return_value=scanner)
    monkeypatch.setattr(worker, "NanoVnaResonanceScanner", factory)
    thread.step_done.connect(
        lambda producer: results.append(producer.take_latest_result()[0])
    )
    thread.run()

    assert [result.averaged_sweeps for result in results] == [1, 1, 2]
    for result, expected in zip(results, (0.1, 0.3, 0.4)):
        np.testing.assert_allclose(result.gamma, expected)
    factory.assert_called_once()


def test_resonance_thread_coalesces_results_while_ui_is_busy(canvas, monkeypatch):
    worker = import_module("NanoVNASaver.vna_resonance.resonance_worker")
    thread = worker.ResonanceScanThread(SimpleNamespace(), 1.5e6, 60e6, 1.0679)
    results = []
    count = 0

    def step():
        nonlocal count
        count += 1
        result = _swr_result(f_res=7e6 + count)
        if count == 100:
            thread.stop()
        return result

    monkeypatch.setattr(
        worker, "NanoVnaResonanceScanner", Mock(return_value=Mock(step=step))
    )
    thread.step_done.connect(
        lambda producer: results.append(producer.take_latest_result()[0]),
        Qt.ConnectionType.QueuedConnection,
    )
    thread.start()
    assert thread.wait(5000)
    QApplication.instance().processEvents()

    assert len(results) == 1
    assert results[0].f_res == 7e6 + 100

    thread._publish_result(_swr_result(f_res=7.1e6))
    QApplication.instance().processEvents()
    assert len(results) == 2
    assert results[-1].f_res == 7.1e6


def test_resonance_retains_first_good_time_when_result_is_superseded(
    canvas, monkeypatch
):
    worker = import_module("NanoVNASaver.vna_resonance.resonance_worker")
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    thread = worker.ResonanceScanThread(SimpleNamespace(), 1.5e6, 60e6, 1.0679)
    window = SimpleNamespace(
        _resonance_scan_thread=thread,
        _resonance_search_started_at=100.0,
        _resonance_time_to_good=None,
        _on_resonance_step=Mock(),
    )
    monkeypatch.setattr(worker, "monotonic", lambda: 102.0)
    thread._publish_result(_swr_result())
    latest = _swr_result(state_after=ScanState.ZOOM_SCAN)
    thread._publish_result(latest)

    NanoVNASaver._on_resonance_step_ready(window, thread)

    assert window._resonance_time_to_good == 2.0
    window._on_resonance_step.assert_called_once_with(latest)


def test_good_scan_refresh_interval_skips_fast_results(canvas, monkeypatch):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    clock = [10.0]
    monkeypatch.setattr(main_window, "monotonic", lambda: clock[0])
    refresh_ms = Mock(value=Mock(return_value=1000))
    thread = Mock()
    window = SimpleNamespace(
        _resonance_scan_thread=thread,
        _resonance_search_started_at=9.0,
        _resonance_time_to_good=None,
        _last_good_refresh_at=None,
        inp_resonance_refresh_ms=refresh_ms,
        _on_resonance_step=Mock(),
    )

    def publish(result):
        thread.take_latest_result.return_value = (result, 9.5)
        main_window.NanoVNASaver._on_resonance_step_ready(window, thread)

    first = _swr_result(state_before=ScanState.ZOOM_SCAN)
    publish(first)
    assert window._resonance_time_to_good == 0.5
    clock[0] = 10.5
    publish(_swr_result())
    window._on_resonance_step.assert_called_once_with(first)

    clock[0] = 11.0
    at_limit = _swr_result()
    publish(at_limit)
    assert window._on_resonance_step.call_args_list == [call(first), call(at_limit)]

    clock[0] = 11.1
    zoom = _swr_result(state_after=ScanState.ZOOM_SCAN)
    publish(zoom)
    transition = _swr_result(state_before=ScanState.ZOOM_SCAN)
    publish(transition)
    assert window._on_resonance_step.call_args_list[-2:] == [
        call(zoom), call(transition)
    ]

    refresh_ms.value.return_value = 0
    latest = _swr_result()
    publish(latest)
    window._on_resonance_step.assert_called_with(latest)


def test_resonance_ignores_notifications_from_stopped_search(canvas):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    old_thread = Mock()
    window = SimpleNamespace(
        _resonance_scan_thread=Mock(),
        _on_resonance_step=Mock(),
    )

    NanoVNASaver._on_resonance_step_ready(window, old_thread)

    old_thread.take_latest_result.assert_not_called()
    window._on_resonance_step.assert_not_called()


def test_resonance_thread_passes_live_controls(canvas, monkeypatch):
    worker = import_module("NanoVNASaver.vna_resonance.resonance_worker")
    app = SimpleNamespace()
    thread = worker.ResonanceScanThread(app, 1.5e6, 60e6, 1.0679, avg=7, pts=12)
    steps = 0

    def step():
        nonlocal steps
        steps += 1
        if steps == 1:
            thread.set_points(4)
        else:
            thread.stop()
        return _swr_result()

    scanner = Mock(step=Mock(side_effect=step))
    factory = Mock(return_value=scanner)
    monkeypatch.setattr(worker, "NanoVnaResonanceScanner", factory)
    thread.run()
    factory.assert_called_once_with(app, 1.5e6, 60e6, 1.0679, avg=7, pts=12)
    scanner.set_points.assert_has_calls([call(12), call(4)])
    with pytest.raises(ValueError, match="between 4 and 101"):
        thread.set_points(102)


@pytest.mark.parametrize("averaged_sweeps", [1, 2, 200])
def test_resonance_state_shows_actual_averaging(canvas, averaged_sweeps):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    frequencies = np.linspace(6.99e6, 7.01e6, 21)
    result = ScanResult(
        state_before=ScanState.GOOD_SCAN,
        state_after=ScanState.GOOD_SCAN,
        cfg=SweepConfig(1, 21, [6.99e6], [7.01e6], 1.0001),
        grid=frequencies,
        gamma=np.exp(1j * np.linspace(-1, 1, len(frequencies))),
        f_res=7e6,
        tau_s=0.0,
        bint_est=None,
        circle_ok=False,
        averaged_sweeps=averaged_sweeps,
    )
    window = SimpleNamespace(
        saveData=Mock(),
        dataUpdated=Mock(),
        resonance_canvas=canvas,
        sweep_control=Mock(),
        lbl_resonance_state=QLabel(),
        lbl_resonance_tau=QLabel(),
        _resonance_step_count=0,
        _resonance_search_started_at=None,
        _resonance_time_to_good=None,
    )

    NanoVNASaver._on_resonance_step(window, result)

    expected_state = "good_scan 1seg 21pts"
    if averaged_sweeps > 1:
        expected_state += f" avg={averaged_sweeps}"
    assert window.lbl_resonance_state.text() == expected_state
    assert "#00cc44" in window.lbl_resonance_state.styleSheet()


@pytest.mark.parametrize(
    ("tau_s", "expected"), [(30.25e-9, "30.25 ns"), (0.0, "0.00 ns"), (None, "—")]
)
def test_resonance_shows_cable_delay(canvas, tau_s, expected):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    window = SimpleNamespace(
        saveData=Mock(),
        dataUpdated=Mock(),
        resonance_canvas=canvas,
        sweep_control=Mock(),
        lbl_resonance_state=QLabel(),
        lbl_resonance_tau=QLabel(),
        _resonance_step_count=0,
        _resonance_search_started_at=None,
        _resonance_time_to_good=None,
    )
    result = _swr_result()
    result.tau_s = tau_s

    NanoVNASaver._on_resonance_step(window, result)

    assert window.lbl_resonance_tau.text() == expected


def test_search_debug_saves_svg_and_matching_s1p_for_each_sweep(
    canvas, monkeypatch, tmp_path
):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    monkeypatch.setattr(main_window, "DEBUG_SEARCH_DIR", tmp_path)
    window = SimpleNamespace(
        saveData=Mock(),
        dataUpdated=Mock(),
        resonance_canvas=canvas,
        sweep_control=Mock(),
        lbl_resonance_state=QLabel(),
        lbl_resonance_tau=QLabel(),
        _resonance_step_count=0,
        _debug_search_dir=None,
        _resonance_search_started_at=None,
        _resonance_time_to_good=None,
    )
    monkeypatch.setattr(vna_scan_peter, "debug_save_search_svg", False)
    main_window.NanoVNASaver._on_resonance_step(window, _swr_result())
    assert not list(tmp_path.iterdir())

    monkeypatch.setattr(vna_scan_peter, "debug_save_search_svg", True)
    results = [
        _swr_result(
            state_before=ScanState.INITIAL_SCAN, state_after=ScanState.ZOOM_SCAN
        ),
        _swr_result(state_before=ScanState.ZOOM_SCAN),
        _swr_result(),
    ]
    results[0].circle_ok = False
    results[0].tau_s = None
    results[-1].averaged_sweeps = 3
    with matplotlib.rc_context({"backend": "svg"}):
        for step, result in enumerate(results, start=2):
            main_window.NanoVNASaver._on_resonance_step(window, result)
            stem = vna_scan_peter._svg_stem(step, result)
            svg = window._debug_search_dir / f"{stem}.svg"
            s1p = svg.with_suffix(".s1p")
            assert ElementTree.parse(svg).getroot().tag.endswith("svg")
            frequencies, gamma = vna_scan_peter.parse_s1p(s1p)
            np.testing.assert_array_equal(frequencies, result.grid.astype(int))
            np.testing.assert_allclose(gamma, result.gamma)
            assert matplotlib.get_backend() == "svg"
    assert len(list(tmp_path.iterdir())) == 1
    assert len(list(tmp_path.rglob("*.svg"))) == 3
    assert len(list(tmp_path.rglob("*.s1p"))) == 3


@pytest.mark.parametrize("failed_export", ["svg", "s1p"])
def test_search_debug_reports_save_errors(
    canvas, monkeypatch, tmp_path, failed_export
):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    monkeypatch.setattr(vna_scan_peter, "debug_save_search_svg", True)
    warning = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    if failed_export == "svg":
        monkeypatch.setattr(
            vna_scan_peter, "save_search_svg",
            Mock(side_effect=OSError("write failed")),
        )
    else:
        monkeypatch.setattr(
            main_window.Touchstone, "save",
            Mock(side_effect=OSError("write failed")),
        )
    window = SimpleNamespace(
        saveData=Mock(), dataUpdated=Mock(), resonance_canvas=canvas,
        sweep_control=Mock(), lbl_resonance_state=QLabel(), lbl_resonance_tau=QLabel(),
        _resonance_step_count=0, _debug_search_dir=tmp_path,
        _resonance_search_started_at=None, _resonance_time_to_good=None,
    )
    main_window.NanoVNASaver._on_resonance_step(window, _swr_result())
    warning.assert_called_once_with(window, "Search debug save error", "write failed")
    window.dataUpdated.assert_called_once()


def test_full_scan_tracks_maximum_and_sets_points_before_start(canvas):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver
    from NanoVNASaver.Settings.Sweep import Sweep
    from NanoVNASaver.Windows.SweepSettings import SweepSettingsWindow

    snapshots = []
    window = SimpleNamespace(
        inp_max_freq_mhz=QLineEdit("30"),
        inp_overview_segments=QLineEdit("200"),
        btn_full_scan=QPushButton(),
        calibration=Mock(isCalculated=True, isValid1Port=Mock(return_value=True)),
        vna=SimpleNamespace(datapoints=5),
        sweep=Sweep(points=5),
        sweep_control=Mock(),
    )
    settings = SimpleNamespace(app=window, chk_logarithmic_sweep=QCheckBox())
    settings.update_logarithmic = MethodType(
        SweepSettingsWindow.update_logarithmic, settings
    )
    settings.chk_logarithmic_sweep.toggled.connect(settings.update_logarithmic)
    window.sweep_settings_window = settings
    window.sweep_start = Mock(
        side_effect=lambda: snapshots.append(
            (
                window.vna.datapoints, window.sweep.copy(),
                settings.chk_logarithmic_sweep.isChecked(),
            )
        )
    )
    window._update_full_scan_button = MethodType(
        NanoVNASaver._update_full_scan_button, window
    )
    window.inp_max_freq_mhz.textChanged.connect(window._update_full_scan_button)
    window._update_full_scan_button()
    assert window.btn_full_scan.text() == "Sweep 0.5 – 30 MHz, 101 pts/segment"

    for maximum, segments in ((60, 200), (45, 3)):
        window.vna.datapoints = 5
        window.sweep.set_points(5)
        settings.update_logarithmic(False)
        window.inp_max_freq_mhz.setText(str(maximum))
        window.inp_overview_segments.setText(str(segments))
        assert window.btn_full_scan.text() == (
            f"Sweep 0.5 – {maximum} MHz, 101 pts/segment"
        )
        NanoVNASaver.sweep_0p5_30_mhz(window)
        window.sweep_control.set_start.assert_called_with(500_000)
        window.sweep_control.set_end.assert_called_with(maximum * 1_000_000)
        window.sweep_control.set_segments.assert_called_with(segments)
        hardware_points, sweep, logarithmic_checked = snapshots[-1]
        assert hardware_points == sweep.points == 101
        assert sweep.properties.logarithmic
        assert logarithmic_checked
    assert window.sweep_start.call_count == 2


def test_logarithmic_setting_syncs_checkbox_and_model(canvas):
    from NanoVNASaver.Settings.Sweep import Sweep
    from NanoVNASaver.Windows.SweepSettings import SweepSettingsWindow

    settings = SimpleNamespace(
        app=SimpleNamespace(sweep=Sweep()), chk_logarithmic_sweep=QCheckBox()
    )
    settings.update_logarithmic = MethodType(
        SweepSettingsWindow.update_logarithmic, settings
    )
    settings.chk_logarithmic_sweep.toggled.connect(settings.update_logarithmic)
    for checked in (True, False, True):
        settings.chk_logarithmic_sweep.setChecked(checked)
        assert settings.app.sweep.properties.logarithmic == checked
    settings.app.sweep.set_logarithmic(False)
    settings.update_logarithmic(True)
    assert settings.chk_logarithmic_sweep.isChecked()
    assert settings.app.sweep.properties.logarithmic
    settings.update_logarithmic(False)
    assert not settings.chk_logarithmic_sweep.isChecked()
    assert not settings.app.sweep.properties.logarithmic


@pytest.mark.parametrize("maximum", ["", "abc", "0"])
def test_full_scan_rejects_invalid_maximum(canvas, monkeypatch, maximum):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    from NanoVNASaver.Settings.Sweep import Sweep

    warning = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    window = SimpleNamespace(
        inp_max_freq_mhz=QLineEdit(maximum),
        calibration=Mock(isCalculated=True, isValid1Port=Mock(return_value=True)),
        vna=SimpleNamespace(datapoints=5),
        sweep=Sweep(points=5),
        sweep_control=Mock(),
        sweep_start=Mock(),
    )
    main_window.NanoVNASaver.sweep_0p5_30_mhz(window)
    warning.assert_called_once_with(
        window, "Invalid maximum frequency", "Max f MHz must be a positive integer."
    )
    window.sweep_start.assert_not_called()
    assert window.vna.datapoints == window.sweep.points == 5


@pytest.mark.parametrize(
    "calculated,complete", [(False, False), (False, True), (True, False)]
)
def test_full_scan_blocks_missing_or_unapplied_calibration(
    canvas, monkeypatch, calculated, complete
):
    main_window = import_module("NanoVNASaver.NanoVNASaver")
    warning = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    window = SimpleNamespace(
        calibration=Mock(
            isCalculated=calculated, isValid1Port=Mock(return_value=complete)
        ),
        inp_max_freq_mhz=QLineEdit("60"),
        btn_full_scan=QPushButton(),
        sweep_start=Mock(),
    )
    main_window.NanoVNASaver._update_full_scan_button(window)
    assert window.btn_full_scan.text() == "Calibration Missing, no sweep possible."
    assert not window.btn_full_scan.isEnabled()
    assert "#e63946" in window.btn_full_scan.styleSheet()
    main_window.NanoVNASaver.sweep_0p5_30_mhz(window)
    window.sweep_start.assert_not_called()
    warning.assert_called_once_with(
        window, "Calibration Missing", "Calibration Missing, no sweep possible."
    )


def test_full_scan_button_follows_calibration_apply_load_and_reset(
    canvas, monkeypatch, tmp_path
):
    from NanoVNASaver.Calibration import Calibration
    from NanoVNASaver.RFTools import Datapoint
    from NanoVNASaver.Windows.CalibrationSettings import CalibrationWindow

    main_window = import_module("NanoVNASaver.NanoVNASaver")
    window = SimpleNamespace(
        calibration=Calibration(),
        inp_max_freq_mhz=QLineEdit("60"),
        btn_full_scan=QPushButton(),
        sweep_control=Mock(btn_stop=Mock(isEnabled=Mock(return_value=False))),
        worker=SimpleNamespace(rawData11=[]),
        settings=Mock(),
        showError=Mock(),
    )
    states = []

    def calibration_changed():
        main_window.NanoVNASaver._update_full_scan_button(window)
        states.append(window.btn_full_scan.isEnabled())

    ideal = Mock(isChecked=Mock(return_value=True))
    calibration_window = SimpleNamespace(
        app=window,
        radio_group=Mock(checkedButton=Mock(return_value=ideal)),
        use_ideal_values=ideal,
        use_coefficients=object(),
        use_s1p_files=object(),
        calibration_status_label=QLabel(),
        calibration_source_label=QLabel(),
        cal_label={name: QLabel() for name in ("short", "open", "load")},
        notes_textedit=Mock(),
        calibration_changed=Mock(emit=Mock(side_effect=calibration_changed)),
    )
    calibration_window.calculate = MethodType(
        CalibrationWindow.calculate, calibration_window
    )
    calibration_window.reset = MethodType(
        CalibrationWindow.reset, calibration_window
    )
    for name, gamma in (("short", -1), ("open", 1), ("load", 0.01)):
        window.calibration.insert(
            name, [Datapoint(500_000, gamma, 0), Datapoint(60_000_000, gamma, 0)]
        )
    calibration_changed()
    assert states == [False]
    calibration_window.calculate()
    assert states[-1]
    assert window.btn_full_scan.text() == "Sweep 0.5 – 60 MHz, 101 pts/segment"
    assert not window.btn_full_scan.styleSheet()
    filename = tmp_path / "valid.cal"
    window.calibration.save(filename)
    calibration_module = import_module("NanoVNASaver.Windows.CalibrationSettings")
    monkeypatch.setattr(
        calibration_module.QtWidgets.QFileDialog, "getOpenFileName",
        lambda **_: (str(filename), ""),
    )
    CalibrationWindow.loadCalibration(calibration_window)
    assert states[-2:] == [False, True]
    calibration_window.reset()
    assert not states[-1]
    assert window.btn_full_scan.text() == "Calibration Missing, no sweep possible."
    window.showError.assert_not_called()


@pytest.mark.parametrize("directory_exists", [False, True])
def test_quick_save_writes_measurement_in_full_scan_directory(
    canvas, monkeypatch, tmp_path, directory_exists
):
    from NanoVNASaver.RFTools import Datapoint

    main_window = import_module("NanoVNASaver.NanoVNASaver")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main_window, "strftime", lambda *_: "20261127_1100")
    information = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "information", information)
    output_dir = tmp_path / "full_scan_peter"
    if directory_exists:
        output_dir.mkdir()
    samples = [Datapoint(7_000_000, 0.1, 0.0), Datapoint(7_100_000, 0.3, 0.1)]
    window = SimpleNamespace(
        data=SimpleNamespace(s11=samples),
        inp_antenna_name=QLineEdit("antenna_xy"),
    )
    main_window.NanoVNASaver.save_s1p_quick(window)
    filename = "20261127_1100_antenna_xy_7p0MHz.s1p"
    path = output_dir / filename
    frequencies, gamma = vna_scan_peter.parse_s1p(path)
    np.testing.assert_array_equal(frequencies, [sample.freq for sample in samples])
    np.testing.assert_allclose(
        gamma, [complex(sample.re, sample.im) for sample in samples]
    )
    assert not list(tmp_path.glob("*.s1p"))
    information.assert_called_once_with(
        window, "Saved", str(path.relative_to(tmp_path))
    )


def test_quick_save_reports_directory_creation_error(canvas, monkeypatch, tmp_path):
    from NanoVNASaver.RFTools import Datapoint

    main_window = import_module("NanoVNASaver.NanoVNASaver")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "full_scan_peter").write_text("occupied")
    warning = Mock()
    information = Mock()
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "warning", warning)
    monkeypatch.setattr(main_window.QtWidgets.QMessageBox, "information", information)
    window = SimpleNamespace(
        data=SimpleNamespace(s11=[Datapoint(7_000_000, 0.1, 0.0)]),
        inp_antenna_name=QLineEdit("antenna_xy"),
    )
    main_window.NanoVNASaver.save_s1p_quick(window)
    warning.assert_called_once()
    assert warning.call_args.args[1] == "Save error"
    information.assert_not_called()
    assert not list(tmp_path.glob("*.s1p"))


def test_sweep_finished_updates_controls_and_markers_without_restarting(canvas):
    from NanoVNASaver.NanoVNASaver import NanoVNASaver

    frequency = QLineEdit("7000000")
    edited = Mock()
    frequency.textEdited.connect(edited)
    window = SimpleNamespace(
        _sweep_control=Mock(),
        markers=[SimpleNamespace(frequencyInput=frequency)],
        sweep_start=Mock(),
    )

    NanoVNASaver.sweepFinished(window)

    window._sweep_control.assert_called_once_with(start=False)
    edited.assert_called_once_with("7000000")
    window.sweep_start.assert_not_called()


def _swr_result(
    f_res=7e6, bint=50e3,
    state_before=ScanState.GOOD_SCAN, state_after=ScanState.GOOD_SCAN,
):
    frequencies = np.linspace(f_res - 100e3, f_res + 100e3, 31)
    phase = 2 * np.arctan(2 * (frequencies - f_res) / bint)
    return ScanResult(
        state_before=state_before,
        state_after=state_after,
        cfg=SweepConfig(
            1, 31, [frequencies[0]], [frequencies[-1]], 1.001
        ),
        grid=frequencies,
        gamma=0.4 + 0.5 * np.exp(1j * (np.pi + phase)),
        f_res=f_res,
        tau_s=0.0,
        bint_est=bint,
        circle_ok=True,
    )


def test_swr_xlim_tracks_small_changes_by_five_percent(canvas):
    first = _swr_result()
    second = _swr_result(f_res=7.01e6, bint=60e3)
    canvas.update_plot(first)
    initial = np.array(canvas._ax_swr.get_xlim())
    canvas.clear()
    canvas.update_plot(second)
    target = np.array(canvas._ax_swr.get_xlim())

    canvas.clear()
    canvas.update_plot(first)
    canvas.update_plot(second)
    np.testing.assert_allclose(
        canvas._ax_swr.get_xlim(), initial + 0.05 * (target - initial),
        rtol=0, atol=1e-10,
    )
    canvas.update_plot(second)
    np.testing.assert_allclose(
        canvas._ax_swr.get_xlim(), initial + 0.0975 * (target - initial),
        rtol=0, atol=1e-10,
    )
    canvas.clear()
    canvas.update_plot(second)
    np.testing.assert_allclose(canvas._ax_swr.get_xlim(), target)


@pytest.mark.parametrize(
    ("state_before", "state_after", "frequency"),
    [
        (ScanState.ZOOM_SCAN, ScanState.ZOOM_SCAN, 7.01e6),
        (ScanState.ZOOM_SCAN, ScanState.GOOD_SCAN, 7.01e6),
        (ScanState.GOOD_SCAN, ScanState.GOOD_SCAN, 8e6),
    ],
)
def test_swr_xlim_updates_immediately_for_zoom_and_large_jumps(
    canvas, state_before, state_after, frequency
):
    result = _swr_result(
        f_res=frequency, state_before=state_before, state_after=state_after
    )
    canvas.update_plot(result)
    target = canvas._ax_swr.get_xlim()
    canvas.clear()
    canvas.update_plot(_swr_result())
    canvas.update_plot(result)
    np.testing.assert_allclose(canvas._ax_swr.get_xlim(), target)


@pytest.fixture
def averaging_scanner(monkeypatch):
    monkeypatch.setattr(vna_scan_peter, "GOOD_PTS", 8)
    source = SimpleNamespace(f_min_hz=1.5e6, f_max_hz=60e6, measure=Mock())
    scanner = ResonanceScanner(source, avg=200)
    scanner._state = ScanState.GOOD_SCAN
    scanner._tau_best = 0.0
    scanner._bint_last = 5000.0
    scanner._narrow_around(7e6, 5000.0)
    monkeypatch.setattr(vna_scan_peter, "_detect", lambda *_: 7e6)
    monkeypatch.setattr(vna_scan_peter, "_resolved_circle", lambda *_: None)
    monkeypatch.setattr(vna_scan_peter, "_estimate_bint", lambda *_: 5000.0)
    return scanner, source


def test_swr_red_points_show_averaged_values_not_raw(
    canvas, averaging_scanner
):
    scanner, source = averaging_scanner
    rng = np.random.default_rng(42)
    samples = []

    def measure(grid):
        phase = 2 * np.arctan(2 * (grid - 7e6) / 5000)
        noise = rng.normal(0, 0.008, len(grid))
        noise = noise + 1j * rng.normal(0, 0.008, len(grid))
        gamma = 0.4 + 0.5 * np.exp(1j * (np.pi + phase)) + noise
        samples.append(gamma.copy())
        return gamma

    source.measure.side_effect = measure
    raw_values, drawn_values = [], []
    first_grid = None
    for index in range(250):
        result = scanner.step()
        if first_grid is None:
            first_grid = result.grid.copy()
        np.testing.assert_allclose(
            result.grid, first_grid, rtol=0, atol=1e-8
        )
        if index < 200:
            continue
        canvas.update_plot(result)
        drawn = np.asarray(canvas._ax_swr.collections[0].get_offsets())
        expected_gamma = np.mean(samples[-200:], axis=0)
        mag = np.minimum(np.abs(expected_gamma), 1 - 1e-12)
        expected_swr = np.clip((1 + mag) / (1 - mag), 1, 6)
        np.testing.assert_allclose(drawn[:, 0], result.grid / 1e6)
        np.testing.assert_allclose(
            drawn[:, 1], expected_swr, rtol=1e-10, atol=1e-12
        )
        assert result.averaged_sweeps == 200
        middle = len(result.grid) // 2
        raw_mag = abs(samples[-1][middle])
        raw_values.append((1 + raw_mag) / (1 - raw_mag))
        drawn_values.append(drawn[middle, 1])
    canvas._canvas.draw()
    raw_jitter = np.std(np.diff(raw_values))
    drawn_jitter = np.std(np.diff(drawn_values))
    assert drawn_jitter < raw_jitter / 50
    print(f"SWR jitter: raw={raw_jitter:.6f}, drawn={drawn_jitter:.6f}")


def test_swr_red_points_move_with_grid_even_without_measurement_noise(
    canvas, averaging_scanner, monkeypatch
):
    scanner, source = averaging_scanner
    history = []
    bandwidth = 5000.0

    def measure(grid):
        phase = 2 * np.arctan(2 * (grid - 7e6) / 5000)
        gamma = 0.4 + 0.5 * np.exp(1j * (np.pi + phase))
        history.append((grid.copy(), gamma.copy()))
        return gamma

    source.measure.side_effect = measure
    monkeypatch.setattr(
        vna_scan_peter, "_estimate_bint", lambda *_: bandwidth
    )
    positions = []
    for index in range(220):
        bandwidth = 4000.0 if index % 2 else 6000.0
        result = scanner.step()
        if index < 200:
            continue
        canvas.update_plot(result)
        drawn = np.asarray(canvas._ax_swr.collections[0].get_offsets())
        point = len(result.grid) // 2 + 1
        frequency = result.grid[point]
        contributions = [
            np.interp(frequency, grid, gamma)
            for grid, gamma in history[-200:]
            if grid[0] <= frequency <= grid[-1]
        ]
        mag = abs(np.mean(contributions))
        expected_swr = np.clip((1 + mag) / (1 - mag), 1, 6)
        assert drawn[point, 1] == pytest.approx(expected_swr)
        assert result.averaged_sweeps == 200
        positions.append(drawn[point].copy())
    canvas._canvas.draw()
    positions = np.array(positions)
    assert len(np.unique(positions[:, 0])) == 2
    assert np.ptp(positions[:, 1]) > 0.1
    print(f"Noiseless moving-grid SWR variation: {np.ptp(positions[:, 1]):.6f}")
