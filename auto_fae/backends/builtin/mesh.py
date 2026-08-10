"""Structured Q4 mesh generation for the parametric plate model.

The mesh is a uniform grid of 4-node quadrilaterals. An optional circular hole
is created by deleting elements whose centroid falls inside the hole and then
pruning orphan nodes.

The deleted-element hole is an approximation: the boundary is stair-stepped, so
stresses right at the hole edge are only indicative. Use an element size of at
most D/8 and treat the hole as a screening tool, not a certification result.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ...config import Hole
from ...errors import MeshError

#: Geometric tolerance for "on this edge" node picking, in mm.
EDGE_TOL = 1.0e-6
MAX_ELEMENTS = 400_000


@dataclass(frozen=True)
class Mesh:
    """Nodes (n, 2) in mm and Q4 connectivity (m, 4), counter-clockwise."""

    nodes: np.ndarray
    elements: np.ndarray
    length: float
    height: float
    thickness: float

    @property
    def n_nodes(self) -> int:
        return int(self.nodes.shape[0])

    @property
    def n_elements(self) -> int:
        return int(self.elements.shape[0])

    @property
    def n_dofs(self) -> int:
        return self.n_nodes * 2

    def element_areas(self) -> np.ndarray:
        """Shoelace area of every element, mm^2."""
        coords = self.nodes[self.elements]
        x, y = coords[:, :, 0], coords[:, :, 1]
        return 0.5 * np.abs(
            np.sum(x * np.roll(y, -1, axis=1) - np.roll(x, -1, axis=1) * y, axis=1)
        )

    @property
    def volume(self) -> float:
        return float(self.element_areas().sum() * self.thickness)


def build_plate_mesh(
    length: float, height: float, thickness: float, size: float, hole: Hole | None = None
) -> Mesh:
    """Mesh a rectangular plate of ``length`` x ``height`` with element edge ``size``."""
    if min(length, height, thickness, size) <= 0:
        raise MeshError("length, height, thickness and mesh size must all be > 0")

    nx = max(1, int(math.ceil(length / size)))
    ny = max(1, int(math.ceil(height / size)))
    if nx * ny > MAX_ELEMENTS:
        raise MeshError(
            f"mesh size {size} mm gives {nx * ny} elements (limit {MAX_ELEMENTS}); "
            "use a coarser mesh"
        )

    xs = np.linspace(0.0, length, nx + 1)
    ys = np.linspace(0.0, height, ny + 1)
    grid_x, grid_y = np.meshgrid(xs, ys)
    nodes = np.column_stack([grid_x.ravel(), grid_y.ravel()])

    corner = np.arange(ny)[:, None] * (nx + 1) + np.arange(nx)[None, :]
    corner = corner.ravel()
    elements = np.column_stack(
        [corner, corner + 1, corner + nx + 2, corner + nx + 1]
    ).astype(np.int64)

    if hole is not None:
        elements = _carve_hole(nodes, elements, hole)
        nodes, elements = _prune_orphans(nodes, elements)

    return Mesh(
        nodes=nodes, elements=elements, length=length, height=height, thickness=thickness
    )


def _carve_hole(nodes: np.ndarray, elements: np.ndarray, hole: Hole) -> np.ndarray:
    centroids = nodes[elements].mean(axis=1)
    distance = np.hypot(centroids[:, 0] - hole.x, centroids[:, 1] - hole.y)
    keep = distance > hole.radius
    if not keep.any():
        raise MeshError("the hole removes every element; check hole size and position")
    if keep.all():
        raise MeshError(
            f"hole (d={hole.diameter} mm) is smaller than one element; "
            "refine the mesh to at most d/8"
        )
    return elements[keep]


def _prune_orphans(nodes: np.ndarray, elements: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Drop nodes no longer attached to an element and renumber connectivity."""
    used = np.unique(elements)
    remap = np.full(nodes.shape[0], -1, dtype=np.int64)
    remap[used] = np.arange(used.size, dtype=np.int64)
    return nodes[used], remap[elements]


def edge_nodes(mesh: Mesh, edge: str, tol: float = EDGE_TOL) -> np.ndarray:
    """Node ids on ``edge``, sorted along the edge (for tributary load sharing)."""
    x, y = mesh.nodes[:, 0], mesh.nodes[:, 1]
    if edge == "left":
        mask, order = np.abs(x - 0.0) <= tol, y
    elif edge == "right":
        mask, order = np.abs(x - mesh.length) <= tol, y
    elif edge == "bottom":
        mask, order = np.abs(y - 0.0) <= tol, x
    elif edge == "top":
        mask, order = np.abs(y - mesh.height) <= tol, x
    else:
        raise MeshError(f"unknown edge {edge!r}")

    ids = np.flatnonzero(mask)
    if ids.size == 0:
        raise MeshError(f"no nodes found on edge {edge!r}")
    return ids[np.argsort(order[ids], kind="stable")]


def tributary_lengths(mesh: Mesh, node_ids: np.ndarray, edge: str) -> np.ndarray:
    """Length of edge each node is responsible for, mm (sums to the edge length)."""
    axis = 1 if edge in ("left", "right") else 0
    coords = mesh.nodes[node_ids, axis]
    weights = np.zeros(node_ids.size, dtype=float)
    segments = np.diff(coords)
    weights[:-1] += segments / 2.0
    weights[1:] += segments / 2.0
    return weights


def outward_normal(edge: str) -> tuple[float, float]:
    """Unit outward normal of a plate edge."""
    normals = {"left": (-1.0, 0.0), "right": (1.0, 0.0),
               "bottom": (0.0, -1.0), "top": (0.0, 1.0)}
    if edge not in normals:
        raise MeshError(f"unknown edge {edge!r}")
    return normals[edge]
