"""Study orchestration: expand -> solve -> collect -> chart -> report.

One MAPDL/builtin session is created for the whole study and reused, matching
the "launch once, loop many" pattern that makes batch automation worthwhile.
"""

from __future__ import annotations

import json
import logging
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

import pandas as pd

from .backends import STATUS_FAILED, create_backend
from .backends.base import Backend, CaseResult
from .config import CaseSpec, dump_case, load_case
from .errors import AutoFaeError, BackendError
from .plotting import plot_sweep
from .results import ResultSet
from .study import ResolvedCase, StudySpec, format_value

logger = logging.getLogger("auto_fae")

CASES_DIRNAME = "cases"
CHARTS_DIRNAME = "charts"
#: Metrics charted against every numeric sweep parameter, when available.
CHART_METRICS = (
    ("max_von_mises_mpa", "max von Mises (MPa)"),
    ("max_displacement_mm", "max displacement (mm)"),
    ("safety_factor", "safety factor (-)"),
    ("mass_kg", "mass (kg)"),
)


@dataclass
class RunSummary:
    """Everything one ``autofae run`` produced."""

    study_name: str
    run_dir: Path
    backend: str
    results: ResultSet
    charts: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    elapsed_s: float = 0.0

    @property
    def n_failed(self) -> int:
        return len(self.results.failed)

    def dataframe(self) -> pd.DataFrame:
        return self.results.to_dataframe()


def run_study(
    study: StudySpec,
    outdir: str | Path = "runs",
    *,
    backend: str | None = None,
    workers: int = 1,
    make_report: bool = True,
    run_dir: str | Path | None = None,
    backend_factory: Callable[[str, dict[str, Any]], Backend] = create_backend,
    case_loader: Callable[[str | Path], Any] = load_case,
    chart_metrics: Sequence[tuple[str, str]] = CHART_METRICS,
) -> RunSummary:
    """Run every case of ``study`` and write results under a timestamped run dir.

    ``backend_factory``/``case_loader``/``chart_metrics`` are the seams the CFD
    package plugs into: same orchestration, its own solvers and metrics.
    """
    cases = study.expand()
    backend_name = (backend or cases[0].spec.backend).lower()
    if backend and backend != cases[0].spec.backend:
        cases = [_retarget(case, backend_name) for case in cases]

    run_path = Path(run_dir) if run_dir else _run_dir(outdir, study.name)
    run_path.mkdir(parents=True, exist_ok=True)
    logger.info("run directory: %s", run_path)
    logger.info("cases to solve: %d (backend: %s, workers: %d)", len(cases), backend_name, workers)

    started = time.perf_counter()
    prepared = _prepare_cases(cases, run_path)
    if workers > 1:
        results = _solve_parallel(prepared, backend_name, workers, backend_factory, case_loader)
    else:
        results = _solve_sequential(prepared, backend_name, backend_factory)
    elapsed = time.perf_counter() - started

    result_set = ResultSet(results=results)
    files = {key: str(path) for key, path in result_set.save(run_path).items()}
    charts = build_charts(result_set, run_path / CHARTS_DIRNAME, chart_metrics=chart_metrics)

    summary = RunSummary(
        study_name=study.name,
        run_dir=run_path,
        backend=backend_name,
        results=result_set,
        charts=charts,
        files=files,
        elapsed_s=elapsed,
    )
    files["metadata"] = str(_write_metadata(study, summary))
    if make_report:
        from .report import write_report  # imported here to keep import cost off the hot path

        files["report"] = str(write_report(summary))
    logger.info(
        "done: %d ok, %d failed in %.2f s", len(result_set.succeeded), summary.n_failed, elapsed
    )
    return summary


def load_run(run_dir: str | Path) -> RunSummary:
    """Rebuild a :class:`RunSummary` from a finished run directory."""
    run_path = Path(run_dir)
    results_file = run_path / "results.json"
    if not results_file.is_file():
        raise AutoFaeError(f"{run_path} does not look like a run directory (no results.json)")

    payload = json.loads(results_file.read_text(encoding="utf-8"))
    results = ResultSet(
        results=[
            CaseResult(
                name=item["name"], backend=item.get("backend", "builtin"),
                status=item.get("status", "ok"), metrics=item.get("metrics", {}),
                artifacts=item.get("artifacts", {}), parameters=item.get("parameters", {}),
                message=item.get("message", ""),
            )
            for item in payload
        ]
    )

    metadata: dict[str, Any] = {}
    metadata_file = run_path / "run.json"
    if metadata_file.is_file():
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))

    charts = {
        path.stem: str(path) for path in sorted((run_path / CHARTS_DIRNAME).glob("*.png"))
    }
    return RunSummary(
        study_name=metadata.get("study", run_path.name),
        run_dir=run_path,
        backend=metadata.get("backend", "builtin"),
        results=results,
        charts=charts,
        elapsed_s=float(metadata.get("elapsed_s", 0.0)),
    )


# --------------------------------------------------------------------------
# case execution
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class _PreparedCase:
    spec: CaseSpec
    parameters: dict[str, Any]
    workdir: Path
    case_file: Path


def _prepare_cases(cases: Sequence[ResolvedCase], run_path: Path) -> list[_PreparedCase]:
    prepared: list[_PreparedCase] = []
    for case in cases:
        workdir = run_path / CASES_DIRNAME / case.spec.name
        workdir.mkdir(parents=True, exist_ok=True)
        case_file = dump_case(case.spec, workdir / "case.yaml")
        prepared.append(
            _PreparedCase(
                spec=case.spec, parameters=dict(case.parameters),
                workdir=workdir, case_file=case_file,
            )
        )
    return prepared


def _solve_sequential(
    cases: Sequence[_PreparedCase], backend_name: str, backend_factory
) -> list[CaseResult]:
    backend = backend_factory(backend_name, cases[0].spec.backend_options if cases else {})
    results: list[CaseResult] = []
    try:
        for index, case in enumerate(cases, start=1):
            logger.info("[%d/%d] %s", index, len(cases), case.spec.name)
            result = _solve_one(backend, case)
            _log_result(result)
            results.append(result)
    finally:
        backend.close()
    return results


def _solve_parallel(
    cases: Sequence[_PreparedCase], backend_name: str, workers: int, backend_factory, case_loader
) -> list[CaseResult]:
    if backend_name != "builtin":
        raise BackendError(
            f"--workers > 1 is only supported for the builtin backend; backend "
            f"'{backend_name}' would need one solver instance and license per worker. "
            "Run with --workers 1."
        )
    payloads = [
        (str(case.case_file), str(case.workdir), backend_name, backend_factory, case_loader)
        for case in cases
    ]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_solve_worker, payloads))

    for result in results:
        _log_result(result)
    return [result.with_parameters(case.parameters) for case, result in zip(cases, results)]


def _solve_worker(payload: tuple) -> CaseResult:
    """Entry point for worker processes: reload the dumped case and solve it."""
    case_file, workdir, backend_name, backend_factory, case_loader = payload
    spec = case_loader(case_file)
    backend = backend_factory(backend_name, spec.backend_options)
    try:
        return _solve_one(
            backend,
            _PreparedCase(spec=spec, parameters={}, workdir=Path(workdir), case_file=Path(case_file)),
        )
    finally:
        backend.close()


def _solve_one(backend: Backend, case: _PreparedCase) -> CaseResult:
    try:
        result = backend.solve(case.spec, case.workdir)
    except AutoFaeError as exc:
        result = _failure(case, backend, str(exc))
    except Exception as exc:  # unexpected: keep the batch alive, record the reason
        logger.exception("case %s crashed", case.spec.name)
        result = _failure(case, backend, f"{type(exc).__name__}: {exc}")
    return result.with_parameters(case.parameters)


def _failure(case: _PreparedCase, backend: Backend, message: str) -> CaseResult:
    return CaseResult(
        name=case.spec.name, backend=backend.name, status=STATUS_FAILED, message=message
    )


def _log_result(result: CaseResult) -> None:
    if not result.ok:
        logger.error("  FAILED: %s", result.message)
        return
    parts = [
        f"{key}={result.metrics[key]:.4g}"
        for key in ("max_von_mises_mpa", "max_displacement_mm", "safety_factor")
        if key in result.metrics
    ]
    logger.info("  ok  %s", "  ".join(parts))


def _retarget(case: ResolvedCase, backend_name: str) -> ResolvedCase:
    from dataclasses import replace

    return ResolvedCase(spec=replace(case.spec, backend=backend_name), parameters=case.parameters)


# --------------------------------------------------------------------------
# charts + metadata
# --------------------------------------------------------------------------
def build_charts(
    results: ResultSet,
    outdir: str | Path,
    chart_metrics: Sequence[tuple[str, str]] = CHART_METRICS,
) -> dict[str, str]:
    """Plot each charted metric against each numeric sweep parameter."""
    frame = results.to_dataframe()
    if frame.empty or "status" not in frame:
        return {}
    frame = frame[frame["status"] == "ok"]
    parameters = [
        column for column in results.parameter_columns
        if column in frame and pd.api.types.is_numeric_dtype(frame[column])
    ]
    if not parameters or len(frame) < 2:
        return {}

    outdir = Path(outdir)
    charts: dict[str, str] = {}
    for parameter in parameters:
        others = [column for column in parameters if column != parameter]
        for metric, label in chart_metrics:
            if metric not in frame or frame[metric].isna().all():
                continue
            series = _chart_series(frame, parameter, others, metric)
            if not series:
                continue
            x_values = sorted(frame[parameter].unique())
            key = f"{metric}__vs__{_slug(parameter)}"
            path = plot_sweep(
                x_values, series, outdir / f"{key}.png",
                title=f"{label} vs {parameter}", x_label=parameter, y_label=label,
            )
            charts[key] = str(path)
    return charts


def _chart_series(
    frame: pd.DataFrame, parameter: str, others: list[str], metric: str
) -> dict[str, list[float]]:
    """One line per combination of the remaining sweep parameters."""
    x_values = sorted(frame[parameter].unique())
    if not others:
        ordered = frame.sort_values(parameter)
        if len(ordered) != len(x_values):
            ordered = ordered.groupby(parameter, as_index=False)[metric].mean()
        return {metric: list(ordered[metric])}

    series: dict[str, list[float]] = {}
    for keys, group in frame.groupby(others, dropna=False):
        keys = keys if isinstance(keys, tuple) else (keys,)
        label = ", ".join(f"{name}={format_value(value)}" for name, value in zip(others, keys))
        lookup = group.set_index(parameter)[metric].to_dict()
        values = [lookup.get(x) for x in x_values]
        if any(value is None for value in values):
            continue
        series[label] = values
    return series


def _write_metadata(study: StudySpec, summary: RunSummary) -> Path:
    path = summary.run_dir / "run.json"
    payload = {
        "study": study.name,
        "source": study.source,
        "mode": study.mode,
        "parameters": study.parameters,
        "backend": summary.backend,
        "n_cases": len(summary.results),
        "n_failed": summary.n_failed,
        "elapsed_s": round(summary.elapsed_s, 3),
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
        },
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def _run_dir(outdir: str | Path, name: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(outdir) / f"{_slug(name)}_{stamp}"


def _slug(text: str) -> str:
    return "".join(char if char.isalnum() or char in "._-" else "_" for char in str(text))
