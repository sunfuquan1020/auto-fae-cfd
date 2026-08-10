"""Turn a converged flow field into the numbers an engineer actually reports.

Cell-centred velocities, the stream function, centreline profiles, the primary
vortex location, and the comparison against the published benchmark.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .grid import StaggeredGrid
from .reference import CavityBenchmark, lookup
from .simple import Solution


@dataclass(frozen=True)
class FlowSummary:
    """Derived fields and scalars of one solved case."""

    x: np.ndarray               # cell centre coordinates
    y: np.ndarray
    u: np.ndarray               # (nx, ny) cell-centred velocities
    v: np.ndarray
    speed: np.ndarray
    pressure: np.ndarray
    stream_function: np.ndarray  # (nx+1, ny+1) on cell corners
    centreline_y: np.ndarray
    centreline_u: np.ndarray
    centreline_x: np.ndarray
    centreline_v: np.ndarray
    vortex: tuple[float, float]
    stream_extremum: float


def summarise(solution: Solution) -> FlowSummary:
    """Interpolate the staggered field onto cell centres and derive the extras."""
    grid = solution.grid
    x, y = grid.cell_centres()
    u_centre = 0.5 * (solution.u[:-1, :] + solution.u[1:, :])
    v_centre = 0.5 * (solution.v[:, :-1] + solution.v[:, 1:])

    stream = stream_function(solution)
    vortex, extremum = primary_vortex(solution, stream)

    return FlowSummary(
        x=x, y=y,
        u=u_centre, v=v_centre,
        speed=np.hypot(u_centre, v_centre),
        pressure=solution.p,
        stream_function=stream,
        centreline_y=y,
        centreline_u=centreline_u(solution),
        centreline_x=x,
        centreline_v=centreline_v(solution),
        vortex=vortex,
        stream_extremum=extremum,
    )


def stream_function(solution: Solution) -> np.ndarray:
    """Stream function on cell corners, psi = 0 on the walls.

    Exact for a staggered field: integrating u over dy between corners is the
    discrete counterpart of d(psi)/dy = u, so the contours are true streamlines
    of the discrete solution rather than of an interpolation of it.
    """
    grid = solution.grid
    stream = np.zeros((grid.nx + 1, grid.ny + 1))
    stream[:, 1:] = np.cumsum(solution.u * grid.dy, axis=1)
    return stream


def primary_vortex(solution: Solution, stream: np.ndarray) -> tuple[tuple[float, float], float]:
    """Location of the strongest stream-function extremum and its value."""
    grid = solution.grid
    index = int(np.argmax(np.abs(stream)))
    i, j = np.unravel_index(index, stream.shape)
    x_corners, y_corners = grid.corners()
    return (float(x_corners[i]), float(y_corners[j])), float(stream[i, j])


def centreline_u(solution: Solution) -> np.ndarray:
    """u along the vertical centreline x = L/2, at the cell centre heights."""
    grid = solution.grid
    faces = grid.u_face_x()
    target = 0.5 * grid.length
    return np.array([np.interp(target, faces, solution.u[:, j]) for j in range(grid.ny)])


def centreline_v(solution: Solution) -> np.ndarray:
    """v along the horizontal centreline y = H/2."""
    grid = solution.grid
    faces = grid.v_face_y()
    target = 0.5 * grid.height
    return np.array([np.interp(target, faces, solution.v[i, :]) for i in range(grid.nx)])


def metrics(
    solution: Solution, summary: FlowSummary, reynolds: float, lid_velocity: float
) -> dict[str, float]:
    """Flat metric dictionary for the results table.

    ``lid_velocity`` is the boundary condition, not a field maximum: the lid
    itself is a wall value and never appears in the stored face velocities.
    """
    grid = solution.grid
    lid = abs(float(lid_velocity)) or 1.0
    index = int(np.argmin(summary.centreline_u))

    values = {
        "reynolds": float(reynolds),
        "converged": 1.0 if solution.converged else 0.0,
        "iterations": float(solution.iterations),
        "residual_continuity": solution.residuals["continuity"],
        "residual_u": solution.residuals["u"],
        "residual_v": solution.residuals["v"],
        "mass_imbalance": solution.mass_imbalance,
        "u_min_centreline": float(summary.centreline_u[index]),
        "y_at_u_min": float(summary.centreline_y[index]),
        "v_max_centreline": float(summary.centreline_v.max()),
        "v_min_centreline": float(summary.centreline_v.min()),
        "stream_extremum": summary.stream_extremum,
        "vortex_x": summary.vortex[0],
        "vortex_y": summary.vortex[1],
        "pressure_range_pa": float(np.ptp(summary.pressure)),
        "n_cells": float(grid.n_cells),
        "solve_time_s": solution.elapsed_s,
    }
    values.update(_benchmark_metrics(summary, reynolds, lid, grid))
    return values


def _benchmark_metrics(
    summary: FlowSummary, reynolds: float, lid: float, grid: StaggeredGrid
) -> dict[str, float]:
    benchmark: CavityBenchmark | None = lookup(reynolds)
    if benchmark is None:
        return {}
    u_min = float(summary.centreline_u.min()) / lid
    return {
        "benchmark_u_min": benchmark.u_min,
        "benchmark_error_pct": 100.0 * (u_min - benchmark.u_min) / abs(benchmark.u_min),
        "benchmark_vortex_x": benchmark.vortex_x,
        "benchmark_vortex_y": benchmark.vortex_y,
        "vortex_offset": float(
            np.hypot(
                summary.vortex[0] / grid.length - benchmark.vortex_x,
                summary.vortex[1] / grid.height - benchmark.vortex_y,
            )
        ),
    }
