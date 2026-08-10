"""Steady incompressible Navier-Stokes by the SIMPLE algorithm.

Finite volume on a staggered grid, exactly the scheme the Fluent documentation
describes for its pressure-based segregated solver:

1. assemble and solve the u and v momentum equations with the current pressure
2. build the pressure-correction (Poisson-like) equation from the mass imbalance
3. correct velocities so they satisfy continuity, and relax pressure
4. repeat until the scaled residuals fall below the tolerance

Convection uses first-order upwind for the implicit coefficients (guaranteed
diagonal dominance) plus an explicit deferred correction towards central
differencing, which recovers second-order accuracy without losing robustness.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import bicgstab, spsolve

from .grid import StaggeredGrid

#: Scaled residuals are normalised by the worst residual seen in these first
#: iterations, the same convention Fluent uses for its residual plot.
NORMALISATION_ITERATIONS = 5
#: The inner (linear) solves must be tighter than the outer SIMPLE target,
#: otherwise the outer residuals stall on the inner solver's own error floor.
INNER_TOLERANCE_FACTOR = 1.0e-3
INNER_TOLERANCE_FLOOR = 1.0e-12
MOMENTUM_SOLVER_ITERATIONS = 300


@dataclass
class Solution:
    """Converged (or stalled) flow field plus its convergence history."""

    grid: StaggeredGrid
    u: np.ndarray                  # (nx+1, ny) face-normal x velocity, m/s
    v: np.ndarray                  # (nx, ny+1) face-normal y velocity, m/s
    p: np.ndarray                  # (nx, ny) cell pressure, Pa
    iterations: int
    converged: bool
    residuals: dict[str, float]
    history: list[tuple[int, float, float, float]] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def mass_imbalance(self) -> float:
        """Largest cell mass imbalance left in the field, kg/s per unit depth."""
        dx, dy = self.grid.dx, self.grid.dy
        divergence = (self.u[:-1, :] - self.u[1:, :]) * dy + (
            self.v[:, :-1] - self.v[:, 1:]
        ) * dx
        return float(np.abs(divergence).max())


def solve_cavity(
    grid: StaggeredGrid,
    density: float,
    viscosity: float,
    lid_velocity: float,
    *,
    relax_uv: float = 0.7,
    relax_p: float = 0.3,
    blending: float = 1.0,
    max_iterations: int = 3000,
    tolerance: float = 1.0e-6,
    progress: callable | None = None,
) -> Solution:
    """Run SIMPLE until the scaled residuals drop below ``tolerance``."""
    nx, ny = grid.nx, grid.ny
    dx, dy = grid.dx, grid.dy

    u = np.zeros(grid.u_shape)
    v = np.zeros(grid.v_shape)
    p = np.zeros(grid.p_shape)
    # Seed the row under the lid, but never the side-wall faces (u = 0 there).
    u[1:nx, -1] = lid_velocity

    inner_tolerance = max(tolerance * INNER_TOLERANCE_FACTOR, INNER_TOLERANCE_FLOOR)
    history: list[tuple[int, float, float, float]] = []
    scales = {"continuity": 0.0, "u": 0.0, "v": 0.0}
    residuals = {"continuity": 1.0, "u": 1.0, "v": 1.0}
    converged = False
    iteration = 0
    started = time.perf_counter()

    while iteration < max_iterations:
        iteration += 1

        u_coeff = _u_momentum(u, v, p, grid, density, viscosity, lid_velocity, blending)
        v_coeff = _v_momentum(u, v, p, grid, density, viscosity, blending)

        raw = {
            "u": _equation_residual(u_coeff, u[1:nx, :]),
            "v": _equation_residual(v_coeff, v[:, 1:ny]),
        }

        u_star, d_u = _solve_momentum(u_coeff, u, relax_uv, grid, "u", inner_tolerance)
        v_star, d_v = _solve_momentum(v_coeff, v, relax_uv, grid, "v", inner_tolerance)

        imbalance = _mass_imbalance(u_star, v_star, grid, density)
        raw["continuity"] = float(np.abs(imbalance).sum())

        correction = _pressure_correction(d_u, d_v, imbalance, grid, density)
        u, v = _correct_velocities(u_star, v_star, correction, d_u, d_v, grid)
        p = p + relax_p * correction

        residuals = _scaled_residuals(raw, scales, iteration)
        history.append((iteration, residuals["continuity"], residuals["u"], residuals["v"]))
        if progress is not None:
            progress(iteration, residuals)

        if max(residuals.values()) < tolerance:
            converged = True
            break

    return Solution(
        grid=grid, u=u, v=v, p=p - p.mean(),
        iterations=iteration, converged=converged, residuals=residuals,
        history=history, elapsed_s=time.perf_counter() - started,
    )


# --------------------------------------------------------------------------
# momentum equations
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class _Coefficients:
    """Five-point coefficients of one momentum equation block."""

    aP: np.ndarray
    aE: np.ndarray
    aW: np.ndarray
    aN: np.ndarray
    aS: np.ndarray
    b: np.ndarray


def _u_momentum(u, v, p, grid, density, viscosity, lid_velocity, blending) -> _Coefficients:
    """Coefficients for the u control volumes (vertical faces i = 1..nx-1)."""
    nx, ny = grid.nx, grid.ny
    dx, dy = grid.dx, grid.dy

    flux_e = 0.5 * density * dy * (u[1:nx, :] + u[2:nx + 1, :])
    flux_w = 0.5 * density * dy * (u[0:nx - 1, :] + u[1:nx, :])
    flux_n = 0.5 * density * dx * (v[0:nx - 1, 1:ny + 1] + v[1:nx, 1:ny + 1])
    flux_s = 0.5 * density * dx * (v[0:nx - 1, 0:ny] + v[1:nx, 0:ny])

    diff_x = viscosity * dy / dx
    diff_y = viscosity * dx / dy

    aE = diff_x + np.maximum(-flux_e, 0.0)
    aW = diff_x + np.maximum(flux_w, 0.0)
    aN = diff_y + np.maximum(-flux_n, 0.0)
    aS = diff_y + np.maximum(flux_s, 0.0)

    # Top and bottom faces of the top/bottom rows are walls: half-cell distance,
    # no convective flux, and the lid drags the fluid with it.
    wall = np.zeros_like(aE)
    source = np.zeros_like(aE)
    wall_diff = 2.0 * viscosity * dx / dy
    aS[:, 0] = 0.0
    wall[:, 0] += wall_diff
    aN[:, -1] = 0.0
    wall[:, -1] += wall_diff
    source[:, -1] += wall_diff * lid_velocity

    aP = aE + aW + aN + aS + wall + (flux_e - flux_w + flux_n - flux_s)

    centre = u[1:nx, :]
    neighbours = {
        "E": u[2:nx + 1, :], "W": u[0:nx - 1, :],
        "N": _shift_north(u[1:nx, :], lid_velocity),
        "S": _shift_south(u[1:nx, :], 0.0),
    }
    source = source + blending * _deferred_correction(
        centre, neighbours, flux_e, flux_w, flux_n, flux_s
    )
    pressure = (p[0:nx - 1, :] - p[1:nx, :]) * dy
    return _Coefficients(aP=aP, aE=aE, aW=aW, aN=aN, aS=aS, b=pressure + source)


def _v_momentum(u, v, p, grid, density, viscosity, blending) -> _Coefficients:
    """Coefficients for the v control volumes (horizontal faces j = 1..ny-1)."""
    nx, ny = grid.nx, grid.ny
    dx, dy = grid.dx, grid.dy

    flux_n = 0.5 * density * dx * (v[:, 1:ny] + v[:, 2:ny + 1])
    flux_s = 0.5 * density * dx * (v[:, 0:ny - 1] + v[:, 1:ny])
    flux_e = 0.5 * density * dy * (u[1:nx + 1, 0:ny - 1] + u[1:nx + 1, 1:ny])
    flux_w = 0.5 * density * dy * (u[0:nx, 0:ny - 1] + u[0:nx, 1:ny])

    diff_x = viscosity * dy / dx
    diff_y = viscosity * dx / dy

    aE = diff_x + np.maximum(-flux_e, 0.0)
    aW = diff_x + np.maximum(flux_w, 0.0)
    aN = diff_y + np.maximum(-flux_n, 0.0)
    aS = diff_y + np.maximum(flux_s, 0.0)

    wall = np.zeros_like(aE)
    wall_diff = 2.0 * viscosity * dy / dx
    aW[0, :] = 0.0
    wall[0, :] += wall_diff
    aE[-1, :] = 0.0
    wall[-1, :] += wall_diff

    aP = aE + aW + aN + aS + wall + (flux_e - flux_w + flux_n - flux_s)

    centre = v[:, 1:ny]
    neighbours = {
        "E": _shift_east(v[:, 1:ny], 0.0), "W": _shift_west(v[:, 1:ny], 0.0),
        "N": v[:, 2:ny + 1], "S": v[:, 0:ny - 1],
    }
    source = blending * _deferred_correction(
        centre, neighbours, flux_e, flux_w, flux_n, flux_s
    )
    pressure = (p[:, 0:ny - 1] - p[:, 1:ny]) * dx
    return _Coefficients(aP=aP, aE=aE, aW=aW, aN=aN, aS=aS, b=pressure + source)


def _deferred_correction(centre, neighbours, flux_e, flux_w, flux_n, flux_s) -> np.ndarray:
    """Upwind minus central convection, evaluated explicitly (Khosla-Rubin).

    Added to the source it cancels the upwind smearing that the implicit
    coefficients introduce, leaving central differencing at convergence.
    """
    upwind = (
        flux_e * np.where(flux_e > 0.0, centre, neighbours["E"])
        - flux_w * np.where(flux_w > 0.0, neighbours["W"], centre)
        + flux_n * np.where(flux_n > 0.0, centre, neighbours["N"])
        - flux_s * np.where(flux_s > 0.0, neighbours["S"], centre)
    )
    central = (
        flux_e * 0.5 * (centre + neighbours["E"])
        - flux_w * 0.5 * (neighbours["W"] + centre)
        + flux_n * 0.5 * (centre + neighbours["N"])
        - flux_s * 0.5 * (neighbours["S"] + centre)
    )
    return upwind - central


def _shift_north(block: np.ndarray, wall_value: float) -> np.ndarray:
    shifted = np.empty_like(block)
    shifted[:, :-1] = block[:, 1:]
    shifted[:, -1] = wall_value
    return shifted


def _shift_south(block: np.ndarray, wall_value: float) -> np.ndarray:
    shifted = np.empty_like(block)
    shifted[:, 1:] = block[:, :-1]
    shifted[:, 0] = wall_value
    return shifted


def _shift_east(block: np.ndarray, wall_value: float) -> np.ndarray:
    shifted = np.empty_like(block)
    shifted[:-1, :] = block[1:, :]
    shifted[-1, :] = wall_value
    return shifted


def _shift_west(block: np.ndarray, wall_value: float) -> np.ndarray:
    shifted = np.empty_like(block)
    shifted[1:, :] = block[:-1, :]
    shifted[0, :] = wall_value
    return shifted


# --------------------------------------------------------------------------
# linear algebra
# --------------------------------------------------------------------------
def _five_point(coeff: _Coefficients, relaxation: float = 1.0) -> csr_matrix:
    """Assemble aP*x - sum(a_nb*x_nb) = b for one rectangular unknown block.

    Neighbours outside the block are boundary values that are identically zero
    here, so they need no matrix entries - their coefficients stay in aP.
    """
    rows, cols = coeff.aP.shape
    index = np.arange(rows * cols).reshape(rows, cols)

    data = [coeff.aP.ravel() / relaxation]
    row_ids = [index.ravel()]
    col_ids = [index.ravel()]

    links = (
        (coeff.aE[:-1, :], index[:-1, :], index[1:, :]),
        (coeff.aW[1:, :], index[1:, :], index[:-1, :]),
        (coeff.aN[:, :-1], index[:, :-1], index[:, 1:]),
        (coeff.aS[:, 1:], index[:, 1:], index[:, :-1]),
    )
    for values, owner, neighbour in links:
        data.append(-values.ravel())
        row_ids.append(owner.ravel())
        col_ids.append(neighbour.ravel())

    size = rows * cols
    return csr_matrix(
        (np.concatenate(data), (np.concatenate(row_ids), np.concatenate(col_ids))),
        shape=(size, size),
    )


def _equation_residual(coeff: _Coefficients, values: np.ndarray) -> float:
    """Sum of |aP*x - sum(a_nb x_nb) - b| for the current field.

    Neighbours outside the block are walls with a zero velocity component, so
    shifting in zeros reproduces the matrix product without assembling it.
    """
    imbalance = (
        coeff.aP * values
        - coeff.aE * _shift_east(values, 0.0)
        - coeff.aW * _shift_west(values, 0.0)
        - coeff.aN * _shift_north(values, 0.0)
        - coeff.aS * _shift_south(values, 0.0)
        - coeff.b
    )
    return float(np.abs(imbalance).sum())


def _solve_momentum(coeff, field_values, relaxation, grid, component, inner_tolerance):
    """Solve one relaxed momentum block, returning the field and the d factors."""
    nx, ny = grid.nx, grid.ny
    interior = field_values[1:nx, :] if component == "u" else field_values[:, 1:ny]

    matrix = _five_point(coeff, relaxation)
    rhs = coeff.b + (1.0 - relaxation) / relaxation * coeff.aP * interior
    guess = interior.ravel()
    solution, _ = bicgstab(
        matrix, rhs.ravel(), x0=guess,
        rtol=inner_tolerance, maxiter=MOMENTUM_SOLVER_ITERATIONS,
    )
    updated = field_values.copy()
    block = solution.reshape(coeff.aP.shape)
    if component == "u":
        updated[1:nx, :] = block
    else:
        updated[:, 1:ny] = block

    area = grid.dy if component == "u" else grid.dx
    return updated, area / (coeff.aP / relaxation)


# --------------------------------------------------------------------------
# pressure correction
# --------------------------------------------------------------------------
def _mass_imbalance(u, v, grid, density) -> np.ndarray:
    """Net mass inflow of every cell, kg/s per unit depth (zero when converged)."""
    dx, dy = grid.dx, grid.dy
    return density * (
        (u[:-1, :] - u[1:, :]) * dy + (v[:, :-1] - v[:, 1:]) * dx
    )


def _pressure_correction(d_u, d_v, imbalance, grid, density) -> np.ndarray:
    """Solve the p' equation with one cell pinned (all-Neumann system)."""
    nx, ny = grid.nx, grid.ny
    dx, dy = grid.dx, grid.dy

    aE = np.zeros((nx, ny))
    aW = np.zeros((nx, ny))
    aN = np.zeros((nx, ny))
    aS = np.zeros((nx, ny))
    aE[:-1, :] = density * d_u * dy          # d_u covers faces i = 1..nx-1
    aW[1:, :] = density * d_u * dy
    aN[:, :-1] = density * d_v * dx
    aS[:, 1:] = density * d_v * dx

    aP = aE + aW + aN + aS
    rhs = imbalance.copy()

    # The pressure level is arbitrary (all-Neumann system): pin cell (0, 0) by
    # turning its equation into p'= 0 before assembly.
    aE[0, 0] = aW[0, 0] = aN[0, 0] = aS[0, 0] = 0.0
    aP[0, 0] = 1.0
    rhs[0, 0] = 0.0

    coeff = _Coefficients(aP=aP, aE=aE, aW=aW, aN=aN, aS=aS, b=rhs)
    return spsolve(_five_point(coeff).tocsc(), rhs.ravel()).reshape(nx, ny)


def _correct_velocities(u_star, v_star, correction, d_u, d_v, grid):
    nx, ny = grid.nx, grid.ny
    u = u_star.copy()
    v = v_star.copy()
    u[1:nx, :] += d_u * (correction[0:nx - 1, :] - correction[1:nx, :])
    v[:, 1:ny] += d_v * (correction[:, 0:ny - 1] - correction[:, 1:ny])
    return u, v


def _scaled_residuals(raw, scales, iteration) -> dict[str, float]:
    """Normalise by the worst residual of the first iterations, as Fluent does."""
    scaled = {}
    for key, value in raw.items():
        if iteration <= NORMALISATION_ITERATIONS:
            scales[key] = max(scales[key], value)
        reference = scales[key]
        scaled[key] = float(value / reference) if reference > 0.0 else 0.0
    return scaled
