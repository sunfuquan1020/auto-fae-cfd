"""Built-in plane-stress backend.

Pure NumPy/SciPy, no license, no install: it makes the whole automation chain
(sweep -> solve -> metrics -> plots -> report) runnable and testable anywhere,
and doubles as a fast pre-screen before spending a solver license on MAPDL.

Scope: linear static, 2D plane stress with thickness, isotropic material.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from ... import units
from ...config import CaseSpec
from ...errors import SolveError
from ...plotting import plot_contour, plot_mesh
from ..base import STATUS_OK, Backend, CaseResult
from .mesh import Mesh, build_plate_mesh
from .solver import Solution, solve_static

#: Deformed-shape plots exaggerate displacement to this fraction of the model span.
DEFORM_FRACTION = 0.06


class BuiltinBackend(Backend):
    """Reference solver used by ``backend: builtin``."""

    name = "builtin"

    def solve(self, case: CaseSpec, workdir: Path) -> CaseResult:
        if case.model.type != "plate":
            raise SolveError(
                f"the builtin backend only supports 'plate' models, got '{case.model.type}'; "
                "use backend 'mapdl' for imported meshes and APDL macros"
            )
        workdir = Path(workdir)
        workdir.mkdir(parents=True, exist_ok=True)

        started = time.perf_counter()
        mesh = self._build_mesh(case)
        solution = solve_static(mesh, case.material, case.boundary, case.loads)
        elapsed = time.perf_counter() - started

        metrics = self._metrics(case, mesh, solution, elapsed)
        artifacts = self._write_artifacts(case, mesh, solution, workdir)
        return CaseResult(
            name=case.name,
            backend=self.name,
            status=STATUS_OK,
            metrics=metrics,
            artifacts=artifacts,
        )

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _build_mesh(case: CaseSpec) -> Mesh:
        model = case.model
        size = case.mesh.resolved_size(reference_length=min(model.length, model.height))
        return build_plate_mesh(
            length=model.length,
            height=model.height,
            thickness=model.thickness,
            size=size,
            hole=model.hole,
        )

    @staticmethod
    def _metrics(case: CaseSpec, mesh: Mesh, solution: Solution, elapsed: float) -> dict:
        magnitude = solution.displacement_magnitude
        max_vm = float(solution.von_mises_nodal.max())
        metrics = {
            "max_von_mises_mpa": max_vm,
            "max_von_mises_elem_mpa": float(solution.von_mises_elem.max()),
            "max_displacement_mm": float(magnitude.max()),
            "max_disp_x_mm": _signed_extreme(solution.displacement[:, 0]),
            "max_disp_y_mm": _signed_extreme(solution.displacement[:, 1]),
            "compliance_nmm": solution.compliance,
            "reaction_x_n": float(solution.reactions[:, 0].sum()),
            "reaction_y_n": float(solution.reactions[:, 1].sum()),
            "n_nodes": float(mesh.n_nodes),
            "n_elements": float(mesh.n_elements),
            "solve_time_s": float(elapsed),
        }
        if case.material.yield_strength and max_vm > 0.0:
            metrics["safety_factor"] = float(case.material.yield_strength / max_vm)
        if case.material.density:
            metrics["mass_kg"] = units.mass_kg(mesh.volume, case.material.density)
        return metrics

    def _write_artifacts(
        self, case: CaseSpec, mesh: Mesh, solution: Solution, workdir: Path
    ) -> dict[str, str]:
        artifacts: dict[str, str] = {}
        if case.outputs.contours:
            scale = _deform_scale(mesh, solution)
            artifacts["von_mises"] = str(
                plot_contour(
                    mesh.nodes, mesh.elements, solution.von_mises_nodal,
                    workdir / "contour_von_mises.png",
                    title=f"{case.name} - von Mises stress",
                    label="von Mises (MPa)",
                    displacement=solution.displacement, deform_scale=scale,
                )
            )
            artifacts["displacement"] = str(
                plot_contour(
                    mesh.nodes, mesh.elements, solution.displacement_magnitude,
                    workdir / "contour_displacement.png",
                    title=f"{case.name} - displacement magnitude",
                    label="|u| (mm)",
                    displacement=solution.displacement, deform_scale=scale,
                )
            )
            artifacts["mesh"] = str(
                plot_mesh(
                    mesh.nodes, mesh.elements, workdir / "mesh.png",
                    title=f"{case.name} - mesh ({mesh.n_elements} elements)",
                )
            )
        if case.outputs.field_data:
            path = workdir / "field.npz"
            np.savez_compressed(
                path,
                nodes=mesh.nodes,
                elements=mesh.elements,
                displacement=solution.displacement,
                von_mises_nodal=solution.von_mises_nodal,
                stress_nodal=solution.stress_nodal,
            )
            artifacts["field_data"] = str(path)
        return artifacts


def _signed_extreme(values: np.ndarray) -> float:
    """Largest magnitude value, keeping its sign (so -3 beats +2)."""
    return float(values[np.argmax(np.abs(values))]) if values.size else 0.0


def _deform_scale(mesh: Mesh, solution: Solution) -> float:
    peak = float(solution.displacement_magnitude.max())
    if peak <= 0.0:
        return 0.0
    return DEFORM_FRACTION * max(mesh.length, mesh.height) / peak
