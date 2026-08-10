"""License-free reference solver (linear static, plane stress)."""

from .backend import BuiltinBackend
from .mesh import Mesh, build_plate_mesh, edge_nodes
from .solver import Solution, solve_static

__all__ = [
    "BuiltinBackend",
    "Mesh",
    "Solution",
    "build_plate_mesh",
    "edge_nodes",
    "solve_static",
]
