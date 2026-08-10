"""CFD figures: velocity field with streamlines, pressure, residuals, profiles.

Head-less (Agg) like the FEA side, so a batch on a cluster node produces the
same pictures as a laptop run.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

FIGURE_DPI = 130
CONTOUR_LEVELS = 32
STREAMLINE_DENSITY = 1.6


def plot_velocity(summary, path: str | Path, *, title: str) -> Path:
    """Velocity magnitude contours with streamlines on top."""
    path = _prepare(path)
    figure, axes = plt.subplots(figsize=(6.2, 5.4))

    contour = axes.contourf(
        summary.x, summary.y, summary.speed.T, levels=CONTOUR_LEVELS, cmap="turbo"
    )
    figure.colorbar(contour, ax=axes, label="|U| (m/s)", shrink=0.85)
    axes.streamplot(
        summary.x, summary.y, summary.u.T, summary.v.T,
        color="white", linewidth=0.6, density=STREAMLINE_DENSITY, arrowsize=0.7,
    )
    _finish(axes, title)
    return _save(figure, path)


def plot_pressure(summary, path: str | Path, *, title: str) -> Path:
    """Static pressure contours (gauge, mean removed)."""
    path = _prepare(path)
    figure, axes = plt.subplots(figsize=(6.2, 5.4))
    contour = axes.contourf(
        summary.x, summary.y, summary.pressure.T, levels=CONTOUR_LEVELS, cmap="coolwarm"
    )
    figure.colorbar(contour, ax=axes, label="p (Pa, gauge)", shrink=0.85)
    axes.contour(
        summary.x, summary.y, summary.stream_function[:-1, :-1].T,
        levels=12, colors="#37474f", linewidths=0.5,
    )
    _finish(axes, title)
    return _save(figure, path)


def plot_residuals(history, path: str | Path, *, title: str, tolerance: float) -> Path:
    """Scaled residual history - the CFD engineer's first sanity check."""
    path = _prepare(path)
    data = np.asarray(history, dtype=float)
    figure, axes = plt.subplots(figsize=(6.6, 4.0))
    for column, label, colour in (
        (1, "continuity", "#1f77b4"), (2, "x-velocity", "#d62728"), (3, "y-velocity", "#2ca02c")
    ):
        axes.semilogy(data[:, 0], np.maximum(data[:, column], 1e-18), label=label, color=colour)
    axes.axhline(tolerance, color="#666666", linestyle="--", linewidth=1.0, label="tolerance")
    # The very first continuity residual is meaningless (the initial field is
    # divergence-free), so keep it out of the axis range.
    tail = data[1:, 1:] if len(data) > 1 else data[:, 1:]
    axes.set_ylim(bottom=max(min(float(tail.min()), tolerance) * 0.1, 1e-16), top=10.0)
    axes.set_xlabel("iteration")
    axes.set_ylabel("scaled residual")
    axes.set_title(title)
    axes.grid(True, alpha=0.3, which="both")
    axes.legend(fontsize=8)
    return _save(figure, path)


def plot_centrelines(summary, path: str | Path, *, title: str, lid_velocity: float) -> Path:
    """u along the vertical centreline and v along the horizontal one."""
    path = _prepare(path)
    figure, (left, right) = plt.subplots(1, 2, figsize=(9.0, 4.0))

    left.plot(summary.centreline_u / lid_velocity, summary.centreline_y, color="#1f77b4")
    left.axvline(0.0, color="#999999", linewidth=0.8)
    left.set_xlabel("u / U_lid")
    left.set_ylabel("y (m)")
    left.set_title("vertical centreline (x = L/2)")
    left.grid(True, alpha=0.3)

    right.plot(summary.centreline_x, summary.centreline_v / lid_velocity, color="#d62728")
    right.axhline(0.0, color="#999999", linewidth=0.8)
    right.set_xlabel("x (m)")
    right.set_ylabel("v / U_lid")
    right.set_title("horizontal centreline (y = H/2)")
    right.grid(True, alpha=0.3)

    figure.suptitle(title)
    return _save(figure, path)


def _prepare(path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _finish(axes, title: str) -> None:
    axes.set_title(title)
    axes.set_xlabel("x (m)")
    axes.set_ylabel("y (m)")
    axes.set_aspect("equal")


def _save(figure, path: Path) -> Path:
    figure.tight_layout()
    figure.savefig(path, dpi=FIGURE_DPI)
    plt.close(figure)
    return path
