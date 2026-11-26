"""Live Matplotlib resonance display: Smith chart + SWR, embedded in Qt."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .vna_scan_peter import _compute_fres_bint, _fit_circle

if TYPE_CHECKING:
    from .vna_scan_peter import ScanResult

_BLUE = "#4477cc"
_RED = "#e63946"
_GREEN = "#00aa00"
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
        row 0: Smith chart | SWR chart   (tall, equal height allocation)
        row 1: info text   | (empty)     (short strip below Smith)

    Call *update_plot(result)* from the main thread after each scanner step.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._fig = Figure()
        self._fig.patch.set_facecolor(_BG)
        gs = GridSpec(
            2, 2, figure=self._fig,
            height_ratios=(4, 1), hspace=0.1, wspace=0.3,
            left=0.02, right=0.98, top=0.96, bottom=0.02,
        )
        self._ax_smith = self._fig.add_subplot(gs[0, 0])
        self._ax_swr   = self._fig.add_subplot(gs[0, 1])
        self._ax_info = self._fig.add_subplot(gs[1, 0])
        self._ax_info.axis("off")

        # Both axes square, top-aligned in their allocated cell
        self._ax_smith.set_anchor("N")
        self._ax_swr.set_box_aspect(1)
        self._ax_swr.set_anchor("N")

        self._canvas = FigureCanvasQTAgg(self._fig)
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
        self._ax_smith.clear()
        self._ax_swr.clear()
        self._ax_info.clear()
        self._ax_info.axis("off")
        self._show_placeholder()

    # ── drawing helpers ───────────────────────────────────────────────────────

    def _show_placeholder(self) -> None:
        _smith_lines(self._ax_smith)
        self._ax_smith.set_title("—", color="#888888", fontsize=9)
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
                   s=50, color=_RED, linewidths=0, zorder=4)

        if result.circle_ok and result.tau_s is not None:
            center, radius = _fit_circle(gamma_corr)
            theta = np.linspace(0, 2 * math.pi, 300)
            ax.fill(
                center.real + radius * np.cos(theta),
                center.imag + radius * np.sin(theta),
                color=_GREEN, alpha=0.4, zorder=2,
            )
            theta_res = float(np.angle(-center))
            dx = radius * math.cos(theta_res)
            dy = radius * math.sin(theta_res)
            ax.plot(
                [center.real - dx, center.real + dx],
                [center.imag - dy, center.imag + dy],
                color=_BLUE, linewidth=1.5, zorder=3,
            )

        state = result.state_after.value
        f_str = f"{result.f_res / 1e6:.4f} MHz" if result.f_res else "—"
        ax.set_title(f"{state}  {f_str}", fontsize=8, color=_BLACK)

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
        ax.scatter(grid / 1e6, swr_meas, s=50, color=_RED, linewidths=0, zorder=5)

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
                    color=_GREEN, linewidth=2.0, zorder=3)
            ax.axvline(f_res / 1e6, color=_BLUE, linewidth=1.2, zorder=4)

            # x-axis: show only where the model curve stays within SWR 1–6
            visible = f_dense[swr_m <= 6.0]
            if len(visible) >= 2:
                margin = (visible[-1] - visible[0]) * 0.05
                ax.set_xlim((visible[0] - margin) / 1e6,
                            (visible[-1] + margin) / 1e6)
            else:
                ax.set_xlim(grid[0] / 1e6, grid[-1] / 1e6)
        elif result.f_res is not None:
            ax.axvline(result.f_res / 1e6, color=_GREEN,
                       linewidth=1.2, linestyle="--", zorder=4)

    def _draw_info(self, result: "ScanResult") -> None:
        ax = self._ax_info
        ax.axis("off")
        if not (result.circle_ok and result.tau_s is not None):
            return

        gamma_corr = self._corrected_gamma(result)
        f_res, bint = _compute_fres_bint(result.grid, gamma_corr)
        q = f_res / bint if bint else float("nan")
        text = (
            f"f_res  {f_res:.0f} Hz\n"
            f"Bint    {bint:.0f} Hz\n"
            f"Q        {q:.1f}"
        )
        ax.text(
            0.05, 0.95, text,
            transform=ax.transAxes,
            ha="left", va="top",
            fontsize=26, fontweight="bold",
            color=_BLUE,
            fontfamily="monospace",
        )

    @staticmethod
    def _corrected_gamma(result: "ScanResult") -> np.ndarray:
        if result.tau_s is not None:
            return result.gamma * np.exp(
                1j * 4.0 * math.pi * result.grid * result.tau_s
            )
        return result.gamma

