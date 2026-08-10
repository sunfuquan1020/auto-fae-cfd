"""CFD study orchestration - the FEA runner, wired to the CFD schema.

Everything generic (run directories, parallel workers, CSV/JSON summaries,
sweep charts, HTML report) is reused from :mod:`auto_fae.runner`; only the case
factory, the backend registry and the charted metrics differ.
"""

from __future__ import annotations

from pathlib import Path

from auto_fae.runner import RunSummary
from auto_fae.runner import run_study as _run_study
from auto_fae.study import StudySpec
from auto_fae.study import load_study as _load_study

from .backends import create_backend
from .config import CfdCaseSpec, load_case

#: Metrics charted against every numeric sweep parameter (e.g. Reynolds number).
CHART_METRICS = (
    ("u_min_centreline", "min u on centreline (m/s)"),
    ("vortex_x", "primary vortex x (m)"),
    ("vortex_y", "primary vortex y (m)"),
    ("iterations", "iterations to converge"),
    ("benchmark_error_pct", "error vs Ghia (%)"),
    ("solve_time_s", "solve time (s)"),
)


def load_study(path: str | Path) -> StudySpec:
    """Load a CFD case or study file."""
    return _load_study(path, case_factory=CfdCaseSpec.from_mapping)


def run_study(study: StudySpec, outdir: str | Path = "runs", **kwargs) -> RunSummary:
    """Run a CFD study with the CFD backends and metrics."""
    kwargs.setdefault("backend_factory", create_backend)
    kwargs.setdefault("case_loader", load_case)
    kwargs.setdefault("chart_metrics", CHART_METRICS)
    return _run_study(study, outdir, **kwargs)
