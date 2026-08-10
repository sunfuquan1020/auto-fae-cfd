"""Matplotlib output: result contours and parameter-sweep charts.

Everything renders head-less (Agg), so the same code works over SSH, in CI and
on a cluster node with no display.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402  (must follow the backend switch)
import numpy as np  # noqa: E402
from matplotlib.tri import Triangulation  # noqa: E402

FIGURE_DPI = 130
CONTOUR_LEVELS = 24


def plot_contour(
    nodes: np.ndarray,
    elements: np.ndarray,
    values: np.ndarray,
    path: str | Path,
    *,
    title: str,
    label: str,
    displacement: np.ndarray | None = None,
    deform_scale: float = 0.0,
) -> Path:
    """Filled contour of a nodal field over a quad mesh (split into triangles)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    coords = nodes.astype(float)
    if displacement is not None and deform_scale:
        coords = coords + displacement * deform_scale

    triangles = np.vstack([elements[:, [0, 1, 2]], elements[:, [0, 2, 3]]])
    triangulation = Triangulation(coords[:, 0], coords[:, 1], triangles)

    span = float(np.ptp(values))
    levels = CONTOUR_LEVELS if span > 0 else 1

    figure, axes = plt.subplots(figsize=_figure_size(coords))
    contour = axes.tricontourf(triangulation, values, levels=levels, cmap="turbo")
    figure.colorbar(contour, ax=axes, label=label, shrink=0.85)
    axes.set_title(title)
    axes.set_xlabel("X (mm)")
    axes.set_ylabel("Y (mm)")
    axes.set_aspect("equal")
    figure.tight_layout()
    figure.savefig(path, dpi=FIGURE_DPI)
    plt.close(figure)
    return path


def plot_mesh(nodes: np.ndarray, elements: np.ndarray, path: str | Path, *, title: str) -> Path:
    """Wireframe of the mesh - the cheapest way to catch a bad hole or bad size."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    figure, axes = plt.subplots(figsize=_figure_size(nodes))
    loops = nodes[elements[:, [0, 1, 2, 3, 0]]]
    segments = np.full((loops.shape[0], 6, 2), np.nan)
    segments[:, :5, :] = loops
    flat = segments.reshape(-1, 2)
    axes.plot(flat[:, 0], flat[:, 1], linewidth=0.4, color="#37474f")
    axes.set_title(title)
    axes.set_xlabel("X (mm)")
    axes.set_ylabel("Y (mm)")
    axes.set_aspect("equal")
    figure.tight_layout()
    figure.savefig(path, dpi=FIGURE_DPI)
    plt.close(figure)
    return path


def plot_sweep(
    x_values: Sequence[float],
    series: dict[str, Sequence[float]],
    path: str | Path,
    *,
    title: str,
    x_label: str,
    y_label: str,
) -> Path:
    """Metric-versus-parameter chart for a study."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    figure, axes = plt.subplots(figsize=(6.4, 4.0))
    for name, values in series.items():
        axes.plot(x_values, values, marker="o", linewidth=1.6, label=name)
    axes.set_title(title)
    axes.set_xlabel(x_label)
    axes.set_ylabel(y_label)
    axes.grid(True, alpha=0.3)
    if len(series) > 1:
        axes.legend()
    figure.tight_layout()
    figure.savefig(path, dpi=FIGURE_DPI)
    plt.close(figure)
    return path


def _figure_size(coords: np.ndarray) -> tuple[float, float]:
    width = float(np.ptp(coords[:, 0])) or 1.0
    height = float(np.ptp(coords[:, 1])) or 1.0
    aspect = height / width
    fig_width = 8.0
    return fig_width, max(2.4, min(8.0, fig_width * aspect + 1.4))
