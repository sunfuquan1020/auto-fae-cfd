"""Physics verification of the SIMPLE solver.

The lid-driven cavity is the standard verification case for an incompressible
solver, so these tests check the things that actually matter: mass
conservation, Stokes symmetry, grid convergence, and agreement with the
published benchmark of Ghia, Ghia & Shin (1982).
"""

from __future__ import annotations

import numpy as np
import pytest

from auto_cfd.grid import StaggeredGrid
from auto_cfd.postprocess import summarise
from auto_cfd.reference import BENCHMARKS, lookup
from auto_cfd.simple import solve_cavity

LID = 1.0
DENSITY = 1.0


def run(reynolds, cells=32, **kwargs):
    grid = StaggeredGrid(nx=cells, ny=cells, length=1.0, height=1.0)
    solution = solve_cavity(
        grid, density=DENSITY, viscosity=DENSITY * LID * 1.0 / reynolds, lid_velocity=LID,
        max_iterations=kwargs.pop("max_iterations", 4000),
        tolerance=kwargs.pop("tolerance", 1e-6), **kwargs,
    )
    return solution, summarise(solution)


def test_solution_satisfies_continuity_to_machine_precision():
    solution, _ = run(100)

    assert solution.converged
    assert solution.mass_imbalance < 1e-12


def test_no_slip_walls_are_respected():
    solution, _ = run(100)

    assert np.allclose(solution.u[0, :], 0.0)      # left wall
    assert np.allclose(solution.u[-1, :], 0.0)     # right wall
    assert np.allclose(solution.v[:, 0], 0.0)      # floor
    assert np.allclose(solution.v[:, -1], 0.0)     # under the lid


def test_creeping_flow_is_symmetric_about_the_vertical_centreline():
    """At Re -> 0 the Stokes solution is antisymmetric in v; ours is within 2%."""
    _, summary = run(1.0, tolerance=1e-8)

    v = summary.centreline_v
    asymmetry = np.abs(v + v[::-1]).max() / np.abs(v).max()
    assert asymmetry < 0.02


def test_centreline_velocity_matches_the_ghia_benchmark_at_re100():
    _, summary = run(100)

    benchmark = BENCHMARKS[100]
    u_min = summary.centreline_u.min() / LID
    assert u_min == pytest.approx(benchmark.u_min, rel=0.05)

    index = int(np.argmin(summary.centreline_u))
    assert summary.centreline_y[index] == pytest.approx(benchmark.y_at_u_min, abs=0.05)


def test_primary_vortex_sits_where_the_benchmark_says():
    _, summary = run(100)

    benchmark = BENCHMARKS[100]
    assert summary.vortex[0] == pytest.approx(benchmark.vortex_x, abs=0.03)
    assert summary.vortex[1] == pytest.approx(benchmark.vortex_y, abs=0.03)


def test_refining_the_mesh_moves_the_answer_towards_the_benchmark():
    reference = BENCHMARKS[100].u_min

    errors = []
    for cells in (16, 32):
        _, summary = run(100, cells=cells)
        errors.append(abs(summary.centreline_u.min() / LID - reference))

    assert errors[1] < errors[0]


def test_higher_reynolds_number_drags_the_vortex_towards_the_centre():
    """A hallmark of the cavity: the vortex centre migrates as Re grows."""
    _, low = run(100)
    _, high = run(1000, cells=48, max_iterations=6000)

    assert high.vortex[1] < low.vortex[1]
    assert abs(high.vortex[0] - 0.5) < abs(low.vortex[0] - 0.5)


def test_upwind_is_more_diffusive_than_central_differencing():
    _, upwind = run(400, cells=24, blending=0.0)
    _, central = run(400, cells=24, blending=1.0)

    reference = BENCHMARKS[400].u_min
    assert abs(upwind.centreline_u.min()) < abs(central.centreline_u.min())
    assert abs(central.centreline_u.min() - reference) < abs(upwind.centreline_u.min() - reference)


def test_reversing_the_lid_mirrors_the_flow():
    grid = StaggeredGrid(nx=24, ny=24, length=1.0, height=1.0)
    forward = solve_cavity(grid, DENSITY, 0.01, LID, tolerance=1e-7)
    backward = solve_cavity(grid, DENSITY, 0.01, -LID, tolerance=1e-7)

    assert np.allclose(forward.u, -backward.u[::-1, :], atol=1e-6)


def test_stream_function_vanishes_on_the_walls():
    solution, summary = run(100, cells=24)

    stream = summary.stream_function
    assert np.allclose(stream[:, 0], 0.0)                     # floor
    assert np.allclose(stream[:, -1], 0.0, atol=1e-9)         # under the lid
    assert np.allclose(stream[0, :], 0.0, atol=1e-9)          # left wall


def test_iteration_cap_reports_a_non_converged_solution():
    solution, _ = run(1000, cells=24, max_iterations=5)

    assert not solution.converged
    assert solution.iterations == 5
    assert len(solution.history) == 5


def test_benchmark_lookup_only_matches_tabulated_reynolds_numbers():
    assert lookup(100.0) is BENCHMARKS[100]
    assert lookup(101.0) is BENCHMARKS[100]      # within the 2% match window
    assert lookup(250.0) is None
