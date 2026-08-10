"""4-node plane-stress quadrilateral (Q4) element.

Isoparametric formulation with 2x2 Gauss integration - the same element family
as ANSYS PLANE182 with KEYOPT(3)=3 (plane stress with thickness).
"""

from __future__ import annotations

import numpy as np

GAUSS_1D = (-1.0 / np.sqrt(3.0), 1.0 / np.sqrt(3.0))
#: Corner order matches the counter-clockwise connectivity produced by the mesher.
CORNERS = np.array([[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]])


def plane_stress_matrix(youngs_modulus: float, poissons_ratio: float) -> np.ndarray:
    """Constitutive matrix D (3x3) for plane stress."""
    e, nu = float(youngs_modulus), float(poissons_ratio)
    factor = e / (1.0 - nu * nu)
    return factor * np.array(
        [[1.0, nu, 0.0], [nu, 1.0, 0.0], [0.0, 0.0, (1.0 - nu) / 2.0]]
    )


def shape_derivatives(xi: float, eta: float) -> np.ndarray:
    """dN/dxi and dN/deta for the four corners, shape (2, 4)."""
    signs_xi, signs_eta = CORNERS[:, 0], CORNERS[:, 1]
    d_xi = 0.25 * signs_xi * (1.0 + signs_eta * eta)
    d_eta = 0.25 * signs_eta * (1.0 + signs_xi * xi)
    return np.vstack([d_xi, d_eta])


def strain_displacement(coords: np.ndarray, xi: float, eta: float) -> tuple[np.ndarray, float]:
    """Return the B matrix (3x8) and the Jacobian determinant at (xi, eta)."""
    local = shape_derivatives(xi, eta)
    jacobian = local @ coords              # (2, 2)
    det = float(np.linalg.det(jacobian))
    if det <= 0.0:
        raise ValueError(f"non-positive Jacobian ({det:.3e}); element is distorted or inverted")
    cartesian = np.linalg.solve(jacobian, local)   # dN/dx, dN/dy -> (2, 4)

    b_matrix = np.zeros((3, 8))
    b_matrix[0, 0::2] = cartesian[0]
    b_matrix[1, 1::2] = cartesian[1]
    b_matrix[2, 0::2] = cartesian[1]
    b_matrix[2, 1::2] = cartesian[0]
    return b_matrix, det


def stiffness(coords: np.ndarray, d_matrix: np.ndarray, thickness: float) -> np.ndarray:
    """Element stiffness matrix (8x8) for corner ``coords`` (4x2), in N/mm."""
    matrix = np.zeros((8, 8))
    for xi in GAUSS_1D:
        for eta in GAUSS_1D:
            b_matrix, det = strain_displacement(coords, xi, eta)
            matrix += b_matrix.T @ d_matrix @ b_matrix * det * thickness
    return matrix


def centroid_b_matrix(coords: np.ndarray) -> np.ndarray:
    """B matrix at the element centre - the sampling point for stress recovery."""
    return strain_displacement(coords, 0.0, 0.0)[0]


def von_mises(stress: np.ndarray) -> np.ndarray:
    """Plane-stress von Mises equivalent stress from [sx, sy, txy] rows."""
    sx, sy, txy = stress[:, 0], stress[:, 1], stress[:, 2]
    return np.sqrt(np.maximum(sx * sx - sx * sy + sy * sy + 3.0 * txy * txy, 0.0))
