"""CFD solver backends.

``builtin``  - the SIMPLE solver in this package. No license, runs anywhere.
``fluent``   - Ansys Fluent via PyFluent. Fluent needs a real mesh file and a
               licensed installation, so instead of pretending a cavity YAML can
               drive it, this backend points at the fully worked PyFluent script
               shipped in ``fluent/`` and explains what to run.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from auto_fae.backends.base import STATUS_FAILED, STATUS_OK, Backend, CaseResult
from auto_fae.errors import BackendError

from .config import CfdCaseSpec
from .grid import StaggeredGrid
from .plotting import plot_centrelines, plot_pressure, plot_residuals, plot_velocity
from .postprocess import metrics as flow_metrics
from .postprocess import summarise
from .simple import solve_cavity

logger = logging.getLogger("auto_cfd")

BACKENDS = ("builtin", "fluent")
FLUENT_SCRIPT = "fluent/fluent_mixing_elbow.py"


class BuiltinCfdBackend(Backend):
    """Steady incompressible SIMPLE solver for the lid-driven cavity."""

    name = "builtin"

    def solve(self, case: CfdCaseSpec, workdir: Path) -> CaseResult:
        workdir = Path(workdir)
        workdir.mkdir(parents=True, exist_ok=True)

        grid = StaggeredGrid(
            nx=case.mesh.nx, ny=case.mesh.ny,
            length=case.model.length, height=case.model.height,
        )
        viscosity, reynolds = case.fluid.resolve(
            abs(case.boundary.lid_velocity), case.model.length
        )
        logger.info(
            "  mesh %dx%d cells | Re = %.4g | mu = %.4g Pa·s | scheme = %s",
            grid.nx, grid.ny, reynolds, viscosity, case.solve.scheme,
        )

        solution = solve_cavity(
            grid,
            density=case.fluid.density,
            viscosity=viscosity,
            lid_velocity=case.boundary.lid_velocity,
            relax_uv=case.solve.relax_uv,
            relax_p=case.solve.relax_p,
            blending=case.solve.blending,
            max_iterations=case.solve.max_iterations,
            tolerance=case.solve.tolerance,
        )
        summary = summarise(solution)

        return CaseResult(
            name=case.name,
            backend=self.name,
            status=STATUS_OK if solution.converged else STATUS_FAILED,
            metrics=flow_metrics(solution, summary, reynolds, case.boundary.lid_velocity),
            artifacts=self._write_artifacts(case, solution, summary, workdir),
            message="" if solution.converged else _stall_message(solution, case),
        )

    @staticmethod
    def _write_artifacts(case, solution, summary, workdir: Path) -> dict[str, str]:
        artifacts: dict[str, str] = {}
        if case.outputs.contours:
            artifacts["velocity"] = str(
                plot_velocity(summary, workdir / "velocity_streamlines.png",
                              title=f"{case.name} - velocity & streamlines")
            )
            artifacts["pressure"] = str(
                plot_pressure(summary, workdir / "pressure.png",
                              title=f"{case.name} - static pressure")
            )
            artifacts["residuals"] = str(
                plot_residuals(solution.history, workdir / "residuals.png",
                               title=f"{case.name} - scaled residuals",
                               tolerance=case.solve.tolerance)
            )
            artifacts["centrelines"] = str(
                plot_centrelines(summary, workdir / "centrelines.png",
                                 title=f"{case.name} - centreline profiles",
                                 lid_velocity=abs(case.boundary.lid_velocity))
            )
        if case.outputs.field_data:
            path = workdir / "field.npz"
            np.savez_compressed(
                path,
                x=summary.x, y=summary.y, u=summary.u, v=summary.v,
                pressure=summary.pressure, stream_function=summary.stream_function,
                residual_history=np.asarray(solution.history, dtype=float),
            )
            artifacts["field_data"] = str(path)
        return artifacts


def _stall_message(solution, case: CfdCaseSpec) -> str:
    worst = max(solution.residuals.items(), key=lambda item: item[1])
    return (
        f"not converged after {solution.iterations} iterations "
        f"(worst scaled residual: {worst[0]} = {worst[1]:.2e}, target {case.solve.tolerance:.0e}). "
        "Raise solve.max_iterations, or lower solve.relax_uv / solve.relax_p."
    )


class FluentBackend(Backend):
    """Placeholder that routes users to the PyFluent script."""

    name = "fluent"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self._options = dict(options or {})

    def solve(self, case: CfdCaseSpec, workdir: Path) -> CaseResult:
        raise BackendError(
            "the 'fluent' backend is not driven from cavity YAML: Fluent needs a real mesh "
            f"and a licensed install. Run the worked PyFluent script instead:\n"
            f"    python {FLUENT_SCRIPT} --help\n"
            "It reproduces this same workflow (launch -> mesh -> models -> BCs -> solve -> "
            "post -> batch sweep) on the official mixing-elbow tutorial mesh. See CFD_USAGE.md."
        )


def create_backend(name: str, options: dict[str, Any] | None = None) -> Backend:
    """Instantiate a CFD backend by registry name."""
    key = str(name).lower()
    if key == "builtin":
        return BuiltinCfdBackend()
    if key == "fluent":
        return FluentBackend(options)
    raise BackendError(f"unknown CFD backend {name!r}; available: {list(BACKENDS)}")
