"""Ansys MAPDL backend, driven through PyMAPDL (``ansys-mapdl-core``).

This is the production path: the same YAML that runs on the built-in solver is
replayed as APDL. One MAPDL session is launched (or connected to) for the whole
study and reused case by case - launching a solver per case wastes both time
and licenses.

Requires ``pip install ansys-mapdl-core`` plus a local Ansys install (Windows or
Linux) or a reachable MAPDL gRPC server.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..config import CaseSpec, LoadSpec
from ..errors import BackendError, SolveError
from ..units import KG_PER_M3_TO_TONNE_PER_MM3, mass_kg
from .base import STATUS_OK, Backend, CaseResult

#: Element type used for the parametric plate model: plane stress with thickness.
PLANE_ELEMENT = "PLANE182"
PLANE_STRESS_WITH_THICKNESS = 3
#: Node picking tolerance as a fraction of the model bounding box.
LOCATION_TOL_FRACTION = 1.0e-4


class MapdlBackend(Backend):
    """Solve cases with Ansys Mechanical APDL."""

    name = "mapdl"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self._options = dict(options or {})
        self._mapdl = None

    # -- session lifecycle -------------------------------------------------
    def _session(self, case_options: dict[str, Any]):
        if self._mapdl is not None:
            return self._mapdl

        options = {**self._options, **case_options}
        pymapdl = _import_pymapdl()
        mode = str(options.get("mode", "launch")).lower()
        try:
            if mode == "connect":
                self._mapdl = pymapdl.Mapdl(
                    ip=options.get("ip", "127.0.0.1"), port=int(options.get("port", 50052))
                )
            elif mode == "launch":
                self._mapdl = pymapdl.launch_mapdl(**_launch_kwargs(options))
            else:
                raise BackendError(f"backend_options.mode must be 'launch' or 'connect', got {mode!r}")
        except BackendError:
            raise
        except Exception as exc:
            raise BackendError(
                f"could not start an MAPDL session ({mode} mode): {exc}\n"
                "  - check that Ansys is installed and licensed on this machine, or\n"
                "  - use backend_options.mode: connect with the ip/port of a running server"
            ) from exc
        return self._mapdl

    def close(self) -> None:
        if self._mapdl is not None:
            try:
                self._mapdl.exit()
            finally:
                self._mapdl = None

    # -- solve -------------------------------------------------------------
    def solve(self, case: CaseSpec, workdir: Path) -> CaseResult:
        workdir = Path(workdir)
        workdir.mkdir(parents=True, exist_ok=True)
        mapdl = self._session(case.backend_options)

        started = time.perf_counter()
        mapdl.clear()
        mapdl.prep7()
        self._define_material(mapdl, case)
        self._build_model(mapdl, case)
        if case.model.type != "macro":
            self._apply_boundary(mapdl, case)
            self._apply_loads(mapdl, case)
        self._run_solution(mapdl, case)
        elapsed = time.perf_counter() - started

        metrics = self._collect_metrics(mapdl, case, elapsed)
        artifacts = self._write_artifacts(mapdl, case, workdir)
        return CaseResult(
            name=case.name,
            backend=self.name,
            status=STATUS_OK,
            metrics=metrics,
            artifacts=artifacts,
        )

    # -- model construction ------------------------------------------------
    @staticmethod
    def _define_material(mapdl, case: CaseSpec) -> None:
        material = case.material
        mapdl.mp("EX", 1, material.youngs_modulus)
        mapdl.mp("PRXY", 1, material.poissons_ratio)
        if material.density:
            mapdl.mp("DENS", 1, material.density * KG_PER_M3_TO_TONNE_PER_MM3)

    def _build_model(self, mapdl, case: CaseSpec) -> None:
        model = case.model
        for key, value in model.parameters.items():
            mapdl.parameters[key.upper()] = value

        if model.type == "plate":
            self._build_plate(mapdl, case)
        elif model.type == "cdb":
            mapdl.cdread("db", _resolve_file(model.file))
            mapdl.allsel()
        elif model.type == "macro":
            mapdl.input(_resolve_file(model.file))
            mapdl.allsel()
        else:  # pragma: no cover - guarded by config validation
            raise SolveError(f"unsupported model type {model.type!r}")

    @staticmethod
    def _build_plate(mapdl, case: CaseSpec) -> None:
        model = case.model
        mapdl.et(1, PLANE_ELEMENT)
        mapdl.keyopt(1, 3, PLANE_STRESS_WITH_THICKNESS)
        mapdl.r(1, model.thickness)

        mapdl.rectng(0.0, model.length, 0.0, model.height)
        if model.hole is not None:
            mapdl.cyl4(model.hole.x, model.hole.y, model.hole.radius)
            mapdl.asba(1, 2)

        mapdl.esize(case.mesh.resolved_size(min(model.length, model.height)))
        mapdl.type(1)
        mapdl.mat(1)
        mapdl.real(1)
        mapdl.amesh("ALL")
        mapdl.allsel()

    # -- boundary conditions and loads ------------------------------------
    @staticmethod
    def _apply_boundary(mapdl, case: CaseSpec) -> None:
        for edge in case.boundary.fixed_edges:
            _select_edge_nodes(mapdl, edge)
            mapdl.d("ALL", "ALL", 0.0)
        mapdl.allsel()

    def _apply_loads(self, mapdl, case: CaseSpec) -> None:
        for load in case.loads:
            _select_edge_nodes(mapdl, load.edge)
            if load.type == "force":
                self._apply_force(mapdl, load)
            else:
                mapdl.sf("ALL", "PRES", load.value)
        mapdl.allsel()

    @staticmethod
    def _apply_force(mapdl, load: LoadSpec) -> None:
        count = int(mapdl.get_value("NODE", 0, "COUNT"))
        if count <= 0:
            raise SolveError(f"no nodes found on edge {load.edge!r} for load application")
        if load.fx:
            mapdl.f("ALL", "FX", load.fx / count)
        if load.fy:
            mapdl.f("ALL", "FY", load.fy / count)

    # -- solution and post-processing --------------------------------------
    @staticmethod
    def _run_solution(mapdl, case: CaseSpec) -> None:
        mapdl.finish()
        mapdl.slashsolu()
        mapdl.antype("STATIC")
        for command in case.solve.apdl:
            mapdl.run(command)
        try:
            mapdl.solve()
        except Exception as exc:
            raise SolveError(f"MAPDL SOLVE failed: {exc}") from exc
        mapdl.finish()
        mapdl.post1()
        mapdl.set("LAST")

    def _collect_metrics(self, mapdl, case: CaseSpec, elapsed: float) -> dict[str, float]:
        post = mapdl.post_processing
        von_mises = post.nodal_eqv_stress()
        displacement = post.nodal_displacement()

        max_vm = float(abs(von_mises).max())
        metrics = {
            "max_von_mises_mpa": max_vm,
            "max_displacement_mm": float((displacement ** 2).sum(axis=1).max() ** 0.5),
            "max_disp_x_mm": _signed_extreme(displacement[:, 0]),
            "max_disp_y_mm": _signed_extreme(displacement[:, 1]),
            "n_nodes": float(mapdl.mesh.n_node),
            "n_elements": float(mapdl.mesh.n_elem),
            "solve_time_s": float(elapsed),
        }
        if case.material.yield_strength and max_vm > 0.0:
            metrics["safety_factor"] = float(case.material.yield_strength / max_vm)

        volume = _model_volume(mapdl)
        if volume and case.material.density:
            metrics["mass_kg"] = mass_kg(volume, case.material.density)
        metrics.update(_reaction_sums(mapdl, case))
        return metrics

    @staticmethod
    def _write_artifacts(mapdl, case: CaseSpec, workdir: Path) -> dict[str, str]:
        if not case.outputs.contours:
            return {}
        plots = {
            "von_mises": ("plot_nodal_eqv_stress", "contour_von_mises.png"),
            "displacement": ("plot_nodal_displacement", "contour_displacement.png"),
        }
        artifacts: dict[str, str] = {}
        for key, (method_name, filename) in plots.items():
            method = getattr(mapdl.post_processing, method_name, None)
            if method is None:  # pragma: no cover - depends on PyMAPDL version
                continue
            path = workdir / filename
            try:
                method(savefig=str(path), off_screen=True)
            except Exception:
                continue  # plotting needs pyvista/VTK; never fail a solved case over a png
            if path.is_file():
                artifacts[key] = str(path)
        return artifacts


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _import_pymapdl():
    try:
        from ansys.mapdl import core as pymapdl
    except ImportError as exc:
        raise BackendError(
            "backend 'mapdl' needs PyMAPDL: pip install ansys-mapdl-core\n"
            "(and an Ansys 2021R1+ install locally, or a reachable MAPDL gRPC server)"
        ) from exc
    return pymapdl


def _launch_kwargs(options: dict[str, Any]) -> dict[str, Any]:
    passthrough = ("exec_file", "version", "run_location", "license_type",
                   "additional_switches", "port", "jobname", "override")
    kwargs: dict[str, Any] = {
        "nproc": int(options.get("nproc", 4)),
        "mode": "grpc",
        "cleanup_on_exit": bool(options.get("cleanup_on_exit", True)),
    }
    for key in passthrough:
        if key in options and options[key] is not None:
            kwargs[key] = options[key]
    if "run_location" in kwargs:
        Path(str(kwargs["run_location"])).mkdir(parents=True, exist_ok=True)
    return kwargs


def _resolve_file(file_ref: str | None) -> str:
    path = Path(str(file_ref)).expanduser()
    if not path.is_file():
        raise SolveError(f"model file not found: {path}")
    return str(path.resolve())


def _select_edge_nodes(mapdl, edge: str, mode: str = "S") -> None:
    """Select the nodes lying on a bounding-box edge (``mode='A'`` adds to the set)."""
    bounds = _model_bounds(mapdl)
    axis, value = _edge_location(edge, bounds)
    span = max(bounds["xmax"] - bounds["xmin"], bounds["ymax"] - bounds["ymin"])
    tol = max(span * LOCATION_TOL_FRACTION, 1.0e-9)
    mapdl.nsel(mode, "LOC", axis, value - tol, value + tol)


def _model_bounds(mapdl) -> dict[str, float]:
    nodes = mapdl.mesh.nodes
    if nodes is None or len(nodes) == 0:
        raise SolveError("the model has no nodes; meshing failed or the macro built nothing")
    return {
        "xmin": float(nodes[:, 0].min()), "xmax": float(nodes[:, 0].max()),
        "ymin": float(nodes[:, 1].min()), "ymax": float(nodes[:, 1].max()),
    }


def _edge_location(edge: str, bounds: dict[str, float]) -> tuple[str, float]:
    mapping = {
        "left": ("X", bounds["xmin"]), "right": ("X", bounds["xmax"]),
        "bottom": ("Y", bounds["ymin"]), "top": ("Y", bounds["ymax"]),
    }
    if edge not in mapping:
        raise SolveError(f"unknown edge {edge!r}")
    return mapping[edge]


def _model_volume(mapdl) -> float | None:
    """Summed element volume in mm^3, or None if MAPDL will not report it."""
    try:
        mapdl.etable("EVOL_", "VOLU")
        mapdl.ssum()
        return float(mapdl.get_value("SSUM", 0, "ITEM", "EVOL_"))
    except Exception:
        return None


def _reaction_sums(mapdl, case: CaseSpec) -> dict[str, float]:
    """Total reaction force on the constrained edges, for a load-path sanity check."""
    try:
        for index, edge in enumerate(case.boundary.fixed_edges):
            _select_edge_nodes(mapdl, edge, mode="S" if index == 0 else "A")
        mapdl.fsum()
        result = {
            "reaction_x_n": float(mapdl.get_value("FSUM", 0, "ITEM", "FX")),
            "reaction_y_n": float(mapdl.get_value("FSUM", 0, "ITEM", "FY")),
        }
    except Exception:
        result = {}
    finally:
        mapdl.allsel()
    return result


def _signed_extreme(values) -> float:
    largest = max(float(values.min()), float(values.max()), key=abs)
    return largest
