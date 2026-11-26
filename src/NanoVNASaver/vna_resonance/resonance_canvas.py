"""Live Matplotlib resonance display: Smith chart + SWR, embedded in Qt."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .vna_scan_peter import ScanState, _compute_fres_bint, _fit_circle

if TYPE_CHECKING:
    from matplotlib.backend_bases import ResizeEvent

    from .vna_scan_peter import ScanResult

_BLUE = "#4477cc"
_RED = "#e63946"
_GREEN = "#00aa00"
_STATE_COLORS = {
    ScanState.INITIAL_SCAN: _RED,
    ScanState.ZOOM_SCAN: "#ff9900",
    ScanState.GOOD_SCAN: _GREEN,
}
_GRID = "#c7c7c7"
_BLACK = "#000000"
_BG = "white"


def _smith_lines(ax) -> None:
    """Draw constant-R and constant-X circles on a Smith chart axis."""

    def gamma(z):
        return (z - 1) / (z + 1)

    x = np.linspace(-100.0, 100.0, 4096)
    for r in (0, 0.2, 0.5, 1, 2, 5):
        p = np.asarray(gamma(r + 1j * x))
        ax.plot(p.real, p.imag, color=_BLACK, linewidth=0.5)
    r = np.linspace(0.0, 100.0, 4096)
    for xv in (0.25, 0.5, 1, 2):
        for sign in (1, -1):
            p = np.asarray(gamma(r + 1j * (sign * xv)))
            ax.plot(p.real, p.imag, color=_BLACK, linewidth=0.5)
    ax.plot([-1.0, 1.0], [0.0, 0.0], color=_GRID, linewidth=0.6)
    ax.set_aspect("equal", adjustable="box")
    ax.set_anchor("N")
    ax.set_xlim(-1.1, 1.1)
    ax.set_ylim(-1.1, 1.1)
    ax.set_facecolor(_BG)
    ax.axis("off")


class ResonanceCanvas(QWidget):
    """Two-panel live plot: Smith chart (left) and SWR (right).

    Layout:
        row 0: single-line info text sized to fill the width of both charts
        row 1: Smith chart | SWR chart (tall, equal height allocation)

    Model colors follow the current scanner state: red for initial scan,
    orange for zoom scan, green for good scan. The Smith circle is unfilled.
    During good_scan, overlapping SWR x-ranges follow each update by 5%.

    Call *update_plot(result)* from the main thread after each scanner step.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._fig = Figure()
        self._fig.patch.set_facecolor(_BG)
        gs = GridSpec(
            2, 2, figure=self._fig,
            height_ratios=(1, 19), hspace=0.10, wspace=0.3,
            left=0.02, right=0.98, top=0.99, bottom=0.12,
        )
        self._gs = gs
        self._ax_smith = self._fig.add_subplot(gs[1, 0])
        self._ax_swr   = self._fig.add_subplot(gs[1, 1])
        self._ax_info = self._fig.add_subplot(gs[0, :])
        self._ax_info.axis("off")
        self._swr_xlim: tuple[float, float] | None = None

        # Both axes square, top-aligned in their allocated cell
        self._ax_smith.set_anchor("N")
        self._ax_swr.set_box_aspect(1)
        self._ax_swr.set_anchor("N")

        self._canvas = FigureCanvasQTAgg(self._fig)
        self._canvas.mpl_connect("resize_event", self._on_resize)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)
        self._show_placeholder()

    # ── public API ────────────────────────────────────────────────────────────

    def update_plot(self, result: "ScanResult") -> None:
        self._ax_smith.clear()
        self._ax_swr.clear()
        self._ax_info.clear()
        self._ax_info.axis("off")
        self._draw_smith(result)
        self._draw_swr(result)
        self._draw_info(result)
        self._canvas.draw_idle()

    def clear(self) -> None:
        self._swr_xlim = None
        self._ax_smith.clear()
        self._ax_swr.clear()
        self._ax_info.clear()
        self._ax_info.axis("off")
        self._show_placeholder()

    # ── drawing helpers ───────────────────────────────────────────────────────

    def _show_placeholder(self) -> None:
        _smith_lines(self._ax_smith)
        self._ax_swr.set_facecolor(_BG)
        self._ax_swr.text(
            0.5, 0.5, "search resonance not active",
            ha="center", va="center",
            transform=self._ax_swr.transAxes, color="#888888", fontsize=9,
        )
        self._ax_swr.axis("off")
        self._canvas.draw_idle()

    def _draw_smith(self, result: "ScanResult") -> None:
        ax = self._ax_smith
        _smith_lines(ax)

        gamma_corr = self._corrected_gamma(result)
        ax.scatter(gamma_corr.real, gamma_corr.imag,
                   s=200, color=_RED, linewidths=0, zorder=4)

        if result.circle_ok and result.tau_s is not None:
            center, radius = _fit_circle(gamma_corr)
            theta = np.linspace(0, 2 * math.pi, 300)
            ax.plot(
                center.real + radius * np.cos(theta),
                center.imag + radius * np.sin(theta),
                color=_STATE_COLORS[result.state_after], linewidth=4.0, zorder=2,
            )
            theta_res = float(np.angle(-center))
            dx = radius * math.cos(theta_res)
            dy = radius * math.sin(theta_res)
            ax.plot(
                [center.real - dx, center.real + dx],
                [center.imag - dy, center.imag + dy],
                color=_BLUE, linewidth=1.5, zorder=3,
            )

    def _draw_swr(self, result: "ScanResult") -> None:
        ax = self._ax_swr
        ax.set_facecolor(_BG)
        for level in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
            ax.axhline(level, color=_GRID, linewidth=0.6)
        ax.set_ylim(1.0, 6.0)
        ax.set_xlabel("Frequency (MHz)", fontsize=8)
        ax.set_ylabel("SWR", fontsize=8)
        ax.tick_params(labelsize=7)

        grid = result.grid
        gamma_corr = self._corrected_gamma(result)
        mag = np.clip(np.abs(gamma_corr), 0.0, 1.0 - 1e-12)
        swr_meas = np.clip((1.0 + mag) / (1.0 - mag), 1.0, 6.0)
        ax.scatter(grid / 1e6, swr_meas, s=200, color=_RED, linewidths=0, zorder=5)

        if result.circle_ok and result.tau_s is not None:
            center, radius = _fit_circle(gamma_corr)
            f_res, bint = _compute_fres_bint(grid, gamma_corr)
            theta_res = float(np.angle(-center))
            f_dense = np.linspace(grid[0], grid[-1], 500)
            delta = 2.0 * np.arctan(2.0 * (f_dense - f_res) / bint)
            gamma_model = center + radius * np.exp(1j * (theta_res + delta))
            mag_m = np.clip(np.abs(gamma_model), 0.0, 1.0 - 1e-12)
            swr_m = (1.0 + mag_m) / (1.0 - mag_m)

            ax.plot(f_dense / 1e6, np.clip(swr_m, 1.0, 10.0),
                    color=_STATE_COLORS[result.state_after],
                    linewidth=4.0, zorder=3)
            ax.axvline(f_res / 1e6, color=_BLUE, linewidth=1.2, zorder=4)

            # Target x-range: where the model curve stays within SWR 1–6.
            visible = f_dense[swr_m <= 6.0]
            if len(visible) >= 2:
                margin = (visible[-1] - visible[0]) * 0.05
                ax.set_xlim((visible[0] - margin) / 1e6,
                            (visible[-1] + margin) / 1e6)
            else:
                ax.set_xlim(grid[0] / 1e6, grid[-1] / 1e6)
        elif result.f_res is not None:
            ax.axvline(result.f_res / 1e6,
                       color=_STATE_COLORS[result.state_after],
                       linewidth=1.2, linestyle="--", zorder=4)

        target = ax.get_xlim()
        previous = self._swr_xlim
        if (
            previous is not None
            and result.state_before == ScanState.GOOD_SCAN
            and result.state_after == ScanState.GOOD_SCAN
            and target[0] < previous[1]
            and target[1] > previous[0]
        ):
            target = (
                previous[0] + 0.05 * (target[0] - previous[0]),
                previous[1] + 0.05 * (target[1] - previous[1]),
            )
        ax.set_xlim(target)
        self._swr_xlim = target

    def _draw_info(self, result: "ScanResult") -> None:
        ax = self._ax_info
        ax.axis("off")
        if not (result.circle_ok and result.tau_s is not None):
            return

        gamma_corr = self._corrected_gamma(result)
        f_res, bint = _compute_fres_bint(result.grid, gamma_corr)
        q = f_res / bint if bint else float("nan")
        text = (
            f"f_res {f_res:.0f} Hz   "
            f"Bint {bint:.0f} Hz   "
            f"Q {q:.1f}"
        )
        ax.text(
            0.0, 0.5, text,
            transform=ax.transAxes,
            ha="left", va="center",
            fontsize=14, fontweight="bold",
            color=_BLUE,
            fontfamily="DejaVu Sans",
        )
        self._fit_info_layout()

    def _on_resize(self, _event: ResizeEvent) -> None:
        self._fit_info_layout()
        self._canvas.draw_idle()

    def _fit_info_layout(self) -> None:
        if not self._ax_info.texts:
            return

        renderer = self._canvas.get_renderer()
        text = self._ax_info.texts[0]
        width = self._ax_info.get_window_extent(renderer).width
        low, high = 1.0, width * 72 / self._fig.dpi
        # Font metrics are rounded to pixels, so measure rather than scale once.
        for _ in range(12):
            size = (low + high) / 2
            text.set_fontsize(size)
            if text.get_window_extent(renderer).width <= width:
                low = size
            else:
                high = size
        text.set_fontsize(low)

        height = self._fig.bbox.height
        info_height = text.get_window_extent(renderer).height + 2
        gap = 4
        plot_height = max(
            1, height * (1 - self._gs.bottom) - 4 - info_height - gap
        )
        self._gs.set_height_ratios((info_height, plot_height))
        self._gs.update(
            top=1 - 4 / height,
            hspace=2 * gap / (info_height + plot_height),
        )
        for ax in (self._ax_info, self._ax_smith, self._ax_swr):
            ax.set_position(ax.get_subplotspec().get_position(self._fig))

    @staticmethod
    def _corrected_gamma(result: "ScanResult") -> np.ndarray:
        if result.tau_s is not None:
            return result.gamma * np.exp(
                1j * 4.0 * math.pi * result.grid * result.tau_s
            )
        return result.gamma

