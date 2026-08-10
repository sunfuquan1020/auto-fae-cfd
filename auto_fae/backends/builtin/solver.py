"""Linear static plane-stress solver: assemble, constrain, solve, recover stress."""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from ...config import BoundarySpec, LoadSpec, MaterialSpec
from ...errors import SolveError
from . import elements as elem
from .mesh import Mesh, edge_nodes, outward_normal, tributary_lengths


@dataclass(frozen=True)
class Solution:
    """Displacements (mm), stresses (MPa) and reactions (N) of a solved model."""

    displacement: np.ndarray      # (n, 2)
    stress_elem: np.ndarray       # (m, 3) [sx, sy, txy] at element centres
    von_mises_elem: np.ndarray    # (m,)
    stress_nodal: np.ndarray      # (n, 3) averaged
    von_mises_nodal: np.ndarray   # (n,)
    reactions: np.ndarray         # (n, 2)
    applied_load: np.ndarray      # (n, 2)
    compliance: float

    @property
    def displacement_magnitude(self) -> np.ndarray:
        return np.linalg.norm(self.displacement, axis=1)


def solve_static(
    mesh: Mesh,
    material: MaterialSpec,
    boundary: BoundarySpec,
    loads: tuple[LoadSpec, ...],
) -> Solution:
    """Solve K u = F for the given mesh, material, constraints and loads."""
    d_matrix = elem.plane_stress_matrix(material.youngs_modulus, material.poissons_ratio)
    edofs = _element_dofs(mesh.elements)
    group_index, group_stiffness, group_b = _element_groups(mesh, d_matrix)

    stiffness = _assemble_stiffness(mesh, edofs, group_index, group_stiffness)
    forces = assemble_loads(mesh, loads)
    fixed = _fixed_dofs(mesh, boundary)

    displacement = _solve_system(stiffness, forces.ravel(), fixed)
    residual = stiffness @ displacement - forces.ravel()

    stress_elem = _element_stress(displacement, edofs, group_index, group_b, d_matrix)
    von_mises_elem = elem.von_mises(stress_elem)
    stress_nodal = _average_to_nodes(mesh, stress_elem)

    return Solution(
        displacement=displacement.reshape(-1, 2),
        stress_elem=stress_elem,
        von_mises_elem=von_mises_elem,
        stress_nodal=stress_nodal,
        von_mises_nodal=elem.von_mises(stress_nodal),
        reactions=residual.reshape(-1, 2),
        applied_load=forces,
        compliance=float(forces.ravel() @ displacement),
    )


# --------------------------------------------------------------------------
# assembly
# --------------------------------------------------------------------------
def _element_dofs(connectivity: np.ndarray) -> np.ndarray:
    """Map (m, 4) node ids to (m, 8) global DOF ids [ux0, uy0, ux1, ...]."""
    dofs = np.empty((connectivity.shape[0], 8), dtype=np.int64)
    dofs[:, 0::2] = connectivity * 2
    dofs[:, 1::2] = connectivity * 2 + 1
    return dofs


def _element_groups(
    mesh: Mesh, d_matrix: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Group geometrically identical elements so each shape is integrated once.

    A structured mesh has exactly one shape, which turns assembly into a single
    8x8 integration plus a vectorised scatter.
    """
    coords = mesh.nodes[mesh.elements]                       # (m, 4, 2)
    shifted = np.round(coords - coords[:, :1, :], 9).reshape(coords.shape[0], 8)
    _, first, inverse = np.unique(shifted, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.ravel()

    try:
        stiffnesses = np.stack(
            [elem.stiffness(coords[i], d_matrix, mesh.thickness) for i in first]
        )
        b_matrices = np.stack([elem.centroid_b_matrix(coords[i]) for i in first])
    except ValueError as exc:
        raise SolveError(f"invalid element geometry: {exc}") from exc
    return inverse, stiffnesses, b_matrices


def _assemble_stiffness(
    mesh: Mesh, edofs: np.ndarray, group_index: np.ndarray, group_stiffness: np.ndarray
):
    rows = np.repeat(edofs, 8, axis=1).ravel()
    cols = np.tile(edofs, (1, 8)).ravel()
    data = group_stiffness.reshape(-1, 64)[group_index].ravel()
    size = mesh.n_dofs
    return coo_matrix((data, (rows, cols)), shape=(size, size)).tocsr()


def assemble_loads(mesh: Mesh, loads: tuple[LoadSpec, ...]) -> np.ndarray:
    """Consistent nodal force vector (n, 2) in N, weighted by tributary length."""
    forces = np.zeros((mesh.n_nodes, 2), dtype=float)
    for load in loads:
        ids = edge_nodes(mesh, load.edge)
        weights = _load_weights(mesh, ids, load.edge)
        if load.type == "force":
            forces[ids, 0] += load.fx * weights
            forces[ids, 1] += load.fy * weights
        else:  # pressure, positive pushes into the surface
            normal = outward_normal(load.edge)
            edge_length = tributary_lengths(mesh, ids, load.edge)
            traction = -load.value * mesh.thickness * edge_length
            forces[ids, 0] += traction * normal[0]
            forces[ids, 1] += traction * normal[1]
    return forces


def _load_weights(mesh: Mesh, ids: np.ndarray, edge: str) -> np.ndarray:
    """Fractions of a resultant force carried by each edge node (sums to 1)."""
    if ids.size == 1:
        return np.ones(1)
    weights = tributary_lengths(mesh, ids, edge)
    total = weights.sum()
    if total <= 0:
        return np.full(ids.size, 1.0 / ids.size)
    return weights / total


def _fixed_dofs(mesh: Mesh, boundary: BoundarySpec) -> np.ndarray:
    if not boundary.fixed_edges:
        return np.empty(0, dtype=np.int64)
    ids = np.unique(np.concatenate([edge_nodes(mesh, edge) for edge in boundary.fixed_edges]))
    return np.sort(np.concatenate([ids * 2, ids * 2 + 1]))


# --------------------------------------------------------------------------
# solve + recovery
# --------------------------------------------------------------------------
def _solve_system(stiffness, forces: np.ndarray, fixed: np.ndarray) -> np.ndarray:
    if fixed.size == 0:
        raise SolveError("model has no constraints; add at least one fixed edge")

    free = np.setdiff1d(np.arange(forces.size), fixed, assume_unique=False)
    if free.size == 0:
        raise SolveError("every DOF is constrained; nothing to solve")

    reduced = stiffness[free][:, free].tocsc()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            solution = spsolve(reduced, forces[free])
        except Exception as exc:  # singular matrix, ill conditioning, ...
            raise SolveError(
                f"linear solve failed ({exc}); the model is probably under-constrained "
                "or split into disconnected pieces"
            ) from exc

    if not np.all(np.isfinite(solution)):
        raise SolveError(
            "solution contains non-finite values; the model is under-constrained "
            "(check that loaded regions are connected to a fixed edge)"
        )

    displacement = np.zeros(forces.size)
    displacement[free] = solution
    return displacement


def _element_stress(
    displacement: np.ndarray,
    edofs: np.ndarray,
    group_index: np.ndarray,
    group_b: np.ndarray,
    d_matrix: np.ndarray,
) -> np.ndarray:
    element_u = displacement[edofs]                       # (m, 8)
    stress = np.empty((edofs.shape[0], 3), dtype=float)
    for group in range(group_b.shape[0]):
        mask = group_index == group
        stress[mask] = element_u[mask] @ (d_matrix @ group_b[group]).T
    return stress


def _average_to_nodes(mesh: Mesh, stress_elem: np.ndarray) -> np.ndarray:
    """Simple element-to-node averaging (unweighted), as used for contour plots."""
    totals = np.zeros((mesh.n_nodes, 3), dtype=float)
    counts = np.zeros(mesh.n_nodes, dtype=float)
    for corner in range(mesh.elements.shape[1]):
        ids = mesh.elements[:, corner]
        np.add.at(totals, ids, stress_elem)
        np.add.at(counts, ids, 1.0)
    counts[counts == 0.0] = 1.0
    return totals / counts[:, None]
