"""Live Matplotlib resonance display: Smith chart + SWR, embedded in Qt."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..RFTools import gamma_to_impedance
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
        Top: tracking and full-scan controls.
        Smith chart (circular, wider) | SWR chart (fills the available plot height).
        Below Smith: orange resistance bar from 50 Ohm to R at f_res (40-60 Ohm).
        Beside it: blue frequency bar (f_set_Hz +/- Bint/2).
        Both bars span the full plot width in equal halves.
        Bottom: black single-line f (MHz), Bint (kHz), and Q text.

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
            1, 2, figure=self._fig, width_ratios=(7, 3), wspace=0.10,
            left=0.02, right=0.98, top=0.99, bottom=0.25,
        )
        self._gs = gs
        self._ax_smith = self._fig.add_subplot(gs[0, 0])
        self._ax_swr   = self._fig.add_subplot(gs[0, 1])
        self._ax_info = self._fig.add_axes((0.02, 0.01, 0.96, 0.06))
        self._ax_info.axis("off")
        self._ax_tuning = self._fig.add_axes((0.02, 0.03, 0.4, 0.045))
        self._ax_tuning.axis("off")
        self._ax_resistance = self._fig.add_axes((0.02, 0.01, 0.4, 0.025))
        self._ax_resistance.axis("off")
        self._f_set_hz = 14_100_000.0
        self._last_result: ScanResult | None = None
        self._swr_xlim: tuple[float, float] | None = None

        self._ax_smith.set_anchor("N")
        self._ax_swr.set_anchor("N")

        self._canvas = FigureCanvasQTAgg(self._fig)
        self._canvas.setMinimumHeight(300)
        self._canvas.mpl_connect("resize_event", self._on_resize)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.controls_layout = QHBoxLayout()
        layout.addLayout(self.controls_layout)
        layout.addWidget(self._canvas, 1)
        self._show_placeholder()

    # ── public API ────────────────────────────────────────────────────────────

    def update_plot(self, result: "ScanResult") -> None:
        self._last_result = result
        self._ax_smith.clear()
        self._ax_swr.clear()
        self._ax_info.clear()
        self._ax_info.axis("off")
        self._draw_smith(result)
        self._draw_swr(result)
        self._draw_info(result)
        self._draw_tuning_bar(result)
        self._draw_resistance_bar(result)
        self._canvas.draw_idle()

    def set_frequency_target(self, f_set_hz: float) -> None:
        if not math.isfinite(f_set_hz) or f_set_hz <= 0:
            raise ValueError("Target frequency must be finite and positive")
        self._f_set_hz = f_set_hz
        if self._last_result is not None:
            self._draw_tuning_bar(self._last_result)
            self._canvas.draw_idle()

    def clear(self) -> None:
        self._last_result = None
        self._swr_xlim = None
        self._ax_tuning.clear()
        self._ax_tuning.axis("off")
        self._ax_resistance.clear()
        self._ax_resistance.axis("off")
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
        self._fit_info_layout()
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
                color=_BLUE, linewidth=6.0, zorder=3,
            )
            tip_x, tip_y = center.real + dx, center.imag + dy
            for side in (-1, 1):
                ax.plot(
                    [tip_x - 0.25 * dx + side * 0.15 * dy, tip_x],
                    [tip_y - 0.25 * dy - side * 0.15 * dx, tip_y],
                    color=_BLUE, linewidth=6.0, zorder=3,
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
            ax.axvline(f_res / 1e6, color=_BLUE, linewidth=4.8, zorder=4)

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

    def _draw_tuning_bar(self, result: "ScanResult") -> None:
        ax = self._ax_tuning
        ax.clear()
        ax.axis("off")
        if not (result.circle_ok and result.tau_s is not None):
            return
        f_res, bint = _compute_fres_bint(
            result.grid, self._corrected_gamma(result)
        )
        if not (math.isfinite(f_res) and math.isfinite(bint) and bint > 0):
            ax.text(0.5, 0.5, "No valid resonance", ha="center",
                    transform=ax.transAxes, fontsize=7)
            return
        target = self._f_set_hz
        left, right = target - bint / 2, target + bint / 2
        ax.axis("on")
        ax.set_facecolor(_BG)
        ax.barh(0, f_res - target, left=target, height=0.8,
                color=_BLUE, zorder=2)
        ax.axvline(target, color=_BLACK, linewidth=1, zorder=3)
        ax.set_xlim(left, right)
        ax.set_ylim(-0.5, 0.5)
        ax.set_yticks([])
        ax.set_xticks([left, target, right])
        ax.set_xticklabels(
            [f"{left:.0f}", f"{target:.0f} Hz", f"{right:.0f}"], fontsize=6
        )
        ax.get_xticklabels()[0].set_ha("left")
        ax.get_xticklabels()[-1].set_ha("right")
        ax.set_title(f"f_res - f_set: {f_res - target:+.0f} Hz", fontsize=7, pad=2)
        self._position_tuning_bars()

    def _draw_resistance_bar(self, result: "ScanResult") -> None:
        ax = self._ax_resistance
        ax.clear()
        ax.axis("off")
        if not (result.circle_ok and result.tau_s is not None):
            return
        gamma_corr = self._corrected_gamma(result)
        f_res, _ = _compute_fres_bint(result.grid, gamma_corr)
        if not math.isfinite(f_res) or not result.grid[0] <= f_res <= result.grid[-1]:
            ax.text(0.5, 0.5, "R_res unavailable", ha="center",
                    transform=ax.transAxes, fontsize=7)
            return
        gamma_res = complex(np.interp(f_res, result.grid, gamma_corr))
        resistance = gamma_to_impedance(gamma_res).real
        if not math.isfinite(resistance):
            ax.text(0.5, 0.5, "R_res unavailable", ha="center",
                    transform=ax.transAxes, fontsize=7)
            return
        ax.axis("on")
        ax.set_facecolor(_BG)
        ax.barh(0, resistance - 50, left=50, height=0.8,
                color="#ff9900", zorder=2)
        ax.axvline(50, color=_BLACK, linewidth=1, zorder=3)
        ax.set_xlim(40, 60)
        ax.set_ylim(-0.5, 0.5)
        ax.set_yticks([])
        ax.set_xticks([40, 50, 60])
        ax.set_xticklabels(["40", "50 Ohm", "60"], fontsize=6)
        ax.get_xticklabels()[0].set_ha("left")
        ax.get_xticklabels()[-1].set_ha("right")
        ax.set_title(f"R_res: {resistance:.1f} Ohm", fontsize=7, pad=2)
        self._position_tuning_bars()

    def _position_tuning_bars(self) -> None:
        height = self._fig.bbox.height
        bottom = (
            self._ax_info.get_position().y1
            + 20 * self._canvas.devicePixelRatioF() / height
        )
        gap = 16 * self._canvas.devicePixelRatioF() / self._fig.bbox.width
        width = (self._gs.right - self._gs.left - gap) / 2
        self._ax_tuning.set_position(
            (self._gs.left + width + gap, bottom, width, 48 / height)
        )
        self._ax_resistance.set_position(
            (self._gs.left, bottom, width, 48 / height)
        )

    def _draw_info(self, result: "ScanResult") -> None:
        ax = self._ax_info
        ax.axis("off")
        if not (result.circle_ok and result.tau_s is not None):
            self._fit_info_layout()
            return

        gamma_corr = self._corrected_gamma(result)
        f_res, bint = _compute_fres_bint(result.grid, gamma_corr)
        q = f_res / bint if bint else float("nan")
        text = (
            f"f {f_res / 1e6:.6f} MHz   "
            f"Bint {bint / 1e3:.3f} kHz   "
            f"Q {q:.0f}"
        )
        ax.text(
            0.0, 0.5, text,
            transform=ax.transAxes,
            ha="left", va="center",
            fontsize=14, fontweight="bold",
            color=_BLACK,
            fontfamily="DejaVu Sans",
        )
        self._fit_info_layout()

    def _on_resize(self, _event: ResizeEvent) -> None:
        self._fit_info_layout()
        self._position_tuning_bars()
        self._canvas.draw_idle()

    def _fit_info_layout(self) -> None:
        height = self._fig.bbox.height
        info_height = 0
        if self._ax_info.texts:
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
            info_height = text.get_window_extent(renderer).height + 2
        self._ax_info.set_position(
            (self._gs.left, 4 / height,
             self._gs.right - self._gs.left, info_height / height)
        )
        self._gs.update(
            bottom=min(
                0.8,
                (48 + 80 * self._canvas.devicePixelRatioF() + info_height + 4)
                / height,
            ),
            top=1 - 4 / height,
        )
        for ax in (self._ax_smith, self._ax_swr):
            ax.set_position(ax.get_subplotspec().get_position(self._fig))

    @staticmethod
    def _corrected_gamma(result: "ScanResult") -> np.ndarray:
        if result.tau_s is not None:
            return result.gamma * np.exp(
                1j * 4.0 * math.pi * result.grid * result.tau_s
            )
        return result.gamma

