"""End-to-end study runs: metrics, artifacts, charts, report, failure handling."""

from __future__ import annotations

import json

import pytest
import yaml

from auto_fae.backends import create_backend
from auto_fae.errors import BackendError
from auto_fae.runner import load_run, run_study
from auto_fae.study import load_study

CASE = {
    "name": "plate",
    "backend": "builtin",
    "model": {"type": "plate", "length": 100.0, "height": 20.0, "thickness": 5.0},
    "mesh": {"size": 5.0},
    "material": {"youngs_modulus": 210000.0, "poissons_ratio": 0.3,
                 "yield_strength": 235.0, "density": 7850.0},
    "boundary": {"fixed_edge": "left"},
    "loads": [{"type": "force", "edge": "right", "fy": -500.0}],
}


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(CASE), encoding="utf-8")
    return path


def _write_study(tmp_path, study, case=None):
    path = tmp_path / "study.yaml"
    path.write_text(yaml.safe_dump({"study": study, "case": case or CASE}), encoding="utf-8")
    return path


def test_single_case_run_writes_metrics_artifacts_and_report(case_file, tmp_path):
    summary = run_study(load_study(case_file), outdir=tmp_path / "runs")

    assert summary.n_failed == 0
    result = summary.results.results[0]
    assert result.metrics["max_displacement_mm"] > 0.0
    assert result.metrics["safety_factor"] == pytest.approx(
        235.0 / result.metrics["max_von_mises_mpa"]
    )
    assert result.metrics["mass_kg"] == pytest.approx(100.0 * 20.0 * 5.0 * 1e-9 * 7850.0)

    run_dir = summary.run_dir
    assert (run_dir / "cases" / "plate" / "contour_von_mises.png").is_file()
    assert (run_dir / "cases" / "plate" / "case.yaml").is_file()
    assert (run_dir / "summary.csv").is_file()
    assert (run_dir / "report.html").is_file()
    assert json.loads((run_dir / "run.json").read_text())["n_cases"] == 1


def test_sweep_produces_one_case_per_combination_and_charts(tmp_path):
    path = _write_study(tmp_path, {"name": "sweep", "parameters": {
        "model.thickness": [4.0, 8.0], "loads.0.fy": [-500.0, -1000.0]}})

    summary = run_study(load_study(path), outdir=tmp_path / "runs")

    assert len(summary.results) == 4
    frame = summary.dataframe()
    assert set(frame["model.thickness"]) == {4.0, 8.0}
    assert summary.charts, "expected sweep charts"
    assert all(chart.endswith(".png") for chart in summary.charts.values())

    thick = frame[frame["model.thickness"] == 8.0]["max_displacement_mm"].max()
    thin = frame[frame["model.thickness"] == 4.0]["max_displacement_mm"].max()
    assert thick < thin, "a thicker plate must deflect less under the same load"


def test_failed_case_is_recorded_without_stopping_the_batch(tmp_path):
    case = {**CASE, "model": {**CASE["model"], "hole": {"diameter": 2.0, "x": 50.0, "y": 10.0}}}
    path = _write_study(tmp_path, {"name": "with_failure",
                                   "parameters": {"mesh.size": [0.5, 5.0]}}, case=case)

    summary = run_study(load_study(path), outdir=tmp_path / "runs")

    assert len(summary.results) == 2
    assert summary.n_failed == 1
    failure = summary.results.failed[0]
    assert "smaller than one element" in failure.message
    assert "失败工况" in (summary.run_dir / "report.html").read_text(encoding="utf-8")


def test_parallel_workers_give_the_same_answers_as_sequential(tmp_path):
    path = _write_study(tmp_path, {"name": "parallel",
                                   "parameters": {"model.thickness": [4.0, 6.0, 8.0]}})
    study = load_study(path)

    sequential = run_study(study, outdir=tmp_path / "seq", workers=1, make_report=False)
    parallel = run_study(study, outdir=tmp_path / "par", workers=3, make_report=False)

    key = "max_von_mises_mpa"
    assert [result.metrics[key] for result in parallel.results.results] == pytest.approx(
        [result.metrics[key] for result in sequential.results.results]
    )
    assert parallel.results.parameter_columns == ["model.thickness"]


def test_parallel_workers_are_refused_for_the_mapdl_backend(tmp_path):
    path = _write_study(tmp_path, {"name": "par_mapdl", "parameters": {"model.thickness": [4.0]}})

    with pytest.raises(BackendError, match="only supported for the builtin backend"):
        run_study(load_study(path), outdir=tmp_path / "runs", backend="mapdl", workers=2)


def test_backend_override_retargets_every_case(case_file, tmp_path):
    summary = run_study(load_study(case_file), outdir=tmp_path / "runs", backend="builtin")

    assert summary.backend == "builtin"
    assert summary.results.results[0].backend == "builtin"


def test_run_can_be_reloaded_and_the_report_regenerated(case_file, tmp_path):
    summary = run_study(load_study(case_file), outdir=tmp_path / "runs")

    reloaded = load_run(summary.run_dir)

    assert reloaded.study_name == summary.study_name
    assert len(reloaded.results) == len(summary.results)
    assert reloaded.results.results[0].metrics == pytest.approx(
        summary.results.results[0].metrics
    )


def test_unknown_backend_name_is_rejected():
    with pytest.raises(BackendError, match="unknown backend"):
        create_backend("nastran")


def test_summary_dataframe_leads_with_case_and_parameters(tmp_path):
    path = _write_study(tmp_path, {"name": "columns", "parameters": {"model.thickness": [4.0]}})

    frame = run_study(load_study(path), outdir=tmp_path / "runs",
                      make_report=False).dataframe()

    assert list(frame.columns)[:4] == ["case", "status", "backend", "model.thickness"]
