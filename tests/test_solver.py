"""Physics checks for the built-in solver, against closed-form solutions."""

from __future__ import annotations

import numpy as np
import pytest

from auto_fae.backends.builtin import build_plate_mesh, solve_static
from auto_fae.backends.builtin.mesh import edge_nodes
from auto_fae.config import BoundarySpec, Hole, LoadSpec, MaterialSpec
from auto_fae.errors import MeshError, SolveError

STEEL = MaterialSpec(name="steel", youngs_modulus=210000.0, poissons_ratio=0.3)
FIX_LEFT = BoundarySpec(fixed_edges=("left",))


def cantilever_tip_deflection(force, length, height, thickness, material):
    """Timoshenko cantilever tip deflection (bending + shear), mm."""
    inertia = thickness * height ** 3 / 12.0
    area = thickness * height
    shear_modulus = material.youngs_modulus / (2.0 * (1.0 + material.poissons_ratio))
    bending = abs(force) * length ** 3 / (3.0 * material.youngs_modulus * inertia)
    shear = 1.2 * abs(force) * length / (shear_modulus * area)
    return bending + shear


def test_cantilever_tip_deflection_matches_beam_theory():
    length, height, thickness, force = 200.0, 20.0, 10.0, -1000.0
    mesh = build_plate_mesh(length, height, thickness, size=1.0)

    solution = solve_static(
        mesh, STEEL, FIX_LEFT, (LoadSpec(type="force", edge="right", fy=force),)
    )

    expected = cantilever_tip_deflection(force, length, height, thickness, STEEL)
    tip = solution.displacement[edge_nodes(mesh, "right"), 1].mean()
    assert tip == pytest.approx(-expected, rel=0.05)


def test_deflection_converges_upward_as_the_mesh_is_refined():
    length, height, thickness, force = 200.0, 20.0, 10.0, -1000.0
    expected = cantilever_tip_deflection(force, length, height, thickness, STEEL)

    deflections = []
    for size in (5.0, 2.5, 1.25):
        mesh = build_plate_mesh(length, height, thickness, size=size)
        solution = solve_static(
            mesh, STEEL, FIX_LEFT, (LoadSpec(type="force", edge="right", fy=force),)
        )
        deflections.append(abs(solution.displacement[:, 1]).max())

    assert deflections == sorted(deflections)          # displacement-based Q4 converges from below
    assert all(value < expected * 1.02 for value in deflections)
    assert deflections[-1] == pytest.approx(expected, rel=0.05)


def test_uniform_tension_reproduces_force_over_area():
    length, height, thickness, force = 100.0, 20.0, 5.0, 10000.0
    mesh = build_plate_mesh(length, height, thickness, size=1.0)

    solution = solve_static(
        mesh, STEEL, FIX_LEFT, (LoadSpec(type="force", edge="right", fx=force),)
    )

    nominal = force / (height * thickness)
    centroids = mesh.nodes[mesh.elements].mean(axis=1)
    mid_span = (centroids[:, 0] > 0.4 * length) & (centroids[:, 0] < 0.6 * length)
    assert solution.stress_elem[mid_span, 0].mean() == pytest.approx(nominal, rel=0.01)

    elongation = solution.displacement[edge_nodes(mesh, "right"), 0].mean()
    assert elongation == pytest.approx(nominal * length / STEEL.youngs_modulus, rel=0.02)


def test_reactions_balance_the_applied_load():
    mesh = build_plate_mesh(120.0, 30.0, 6.0, size=2.0)
    loads = (LoadSpec(type="force", edge="right", fx=800.0, fy=-1500.0),)

    solution = solve_static(mesh, STEEL, FIX_LEFT, loads)

    assert solution.reactions[:, 0].sum() == pytest.approx(-800.0, abs=1e-6 * 800.0)
    assert solution.reactions[:, 1].sum() == pytest.approx(1500.0, abs=1e-6 * 1500.0)


def test_pressure_load_pushes_into_the_surface():
    mesh = build_plate_mesh(100.0, 20.0, 5.0, size=2.0)
    loads = (LoadSpec(type="pressure", edge="top", value=1.0),)

    solution = solve_static(mesh, STEEL, FIX_LEFT, loads)

    total = solution.applied_load[:, 1].sum()
    assert total == pytest.approx(-1.0 * 100.0 * 5.0)   # p * edge length * thickness, downward
    assert solution.displacement[:, 1].min() < 0.0


def test_hole_raises_the_peak_stress_above_the_nominal_value():
    length, height, thickness = 200.0, 60.0, 5.0
    hole = Hole(diameter=20.0, x=100.0, y=30.0)
    load = LoadSpec(type="force", edge="right", fx=30000.0)

    solid = solve_static(
        build_plate_mesh(length, height, thickness, 1.0), STEEL, FIX_LEFT, (load,)
    )
    perforated = solve_static(
        build_plate_mesh(length, height, thickness, 1.0, hole=hole), STEEL, FIX_LEFT, (load,)
    )

    nominal = 30000.0 / (height * thickness)
    peak = perforated.von_mises_nodal.max()
    assert peak > 2.0 * nominal
    assert peak > solid.von_mises_nodal.max()


def test_unconstrained_model_reports_a_useful_error():
    mesh = build_plate_mesh(100.0, 20.0, 5.0, size=5.0)
    empty_boundary = BoundarySpec(fixed_edges=())

    with pytest.raises(SolveError, match="no constraints"):
        solve_static(mesh, STEEL, empty_boundary,
                     (LoadSpec(type="force", edge="right", fy=-10.0),))


def test_hole_smaller_than_one_element_is_rejected():
    hole = Hole(diameter=2.0, x=50.0, y=10.0)

    with pytest.raises(MeshError, match="smaller than one element"):
        build_plate_mesh(100.0, 20.0, 5.0, size=10.0, hole=hole)


def test_hole_removes_elements_and_prunes_orphan_nodes():
    solid = build_plate_mesh(100.0, 40.0, 5.0, size=2.0)
    perforated = build_plate_mesh(100.0, 40.0, 5.0, size=2.0,
                                  hole=Hole(diameter=20.0, x=50.0, y=20.0))

    assert perforated.n_elements < solid.n_elements
    assert perforated.n_nodes < solid.n_nodes
    assert np.unique(perforated.elements).size == perforated.n_nodes
    assert perforated.volume < solid.volume


def test_too_fine_a_mesh_is_rejected_before_it_eats_the_machine():
    with pytest.raises(MeshError, match="limit"):
        build_plate_mesh(1000.0, 1000.0, 5.0, size=0.5)
