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
            assert text == "f 7.000000 MHz   Bint 50.000 kHz   Q 140"
            assert to_rgba(canvas._ax_info.texts[0].get_color()) == to_rgba("black")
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
        inp_resonance_f_max_hz=QLineEdit("60000000"),
        inp_resonance_step_ratio=QLineEdit("1.0679"),
        inp_resonance_avg=QLineEdit("7"),
        inp_resonance_pts=Mock(value=Mock(return_value=12)),
        chk_search_resonance=checkbox,
        lbl_resonance_state=QLabel(),
        resonance_canvas=canvas,
        charts_tabs=tabs,
        _resonance_scan_thread=None,
        _on_resonance_step=Mock(),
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
    clock[0] = 100.34
    NanoVNASaver._on_resonance_step(window, _swr_result())
    assert window.lbl_resonance_state.text() == (
        "good_scan 1seg 31pts (time to good 0.34 s)"
    )
    clock[0] = 110.0
    averaged = _swr_result()
    averaged.averaged_sweeps = 2
    NanoVNASaver._on_resonance_step(window, averaged)
    assert window.lbl_resonance_state.text() == (
        "good_scan 1seg 31pts avg=2 (time to good 0.34 s)"
    )

    tabs.setCurrentWidget(charts)
    checkbox.setChecked(False)
    assert tabs.currentWidget() is charts
    thread.stop.assert_called_once()
    thread.wait.assert_called_once()
    assert window._resonance_search_started_at is None
    assert window._resonance_time_to_good is None

    clock[0] = 200.0
    checkbox.setChecked(True)
    assert window._resonance_time_to_good is None
    clock[0] = 200.52
    NanoVNASaver._on_resonance_step(window, _swr_result())
    assert window.lbl_resonance_state.text().endswith("(time to good 0.52 s)")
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
    thread.step_done.connect(results.append)
    thread.run()

    assert [result.averaged_sweeps for result in results] == [1, 1, 2]
    for result, expected in zip(results, (0.1, 0.3, 0.4)):
        np.testing.assert_allclose(result.gamma, expected)
    factory.assert_called_once()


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
        sweep_control=Mock(), lbl_resonance_state=QLabel(),
        _resonance_step_count=0, _debug_search_dir=tmp_path,
        _resonance_search_started_at=None, _resonance_time_to_good=None,
    )
    main_window.NanoVNASaver._on_resonance_step(window, _swr_result())
    warning.assert_called_once_with(window, "Search debug save error", "write failed")
    window.dataUpdated.assert_called_once()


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
