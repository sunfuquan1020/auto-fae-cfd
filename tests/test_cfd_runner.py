"""CFD study runs end to end: metrics, artifacts, sweeps, report, CLI."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from auto_cfd.backends import create_backend
from auto_cfd.cli import main
from auto_cfd.runner import load_study, run_study
from auto_fae.cli import EXIT_CASE_FAILURES, EXIT_ERROR, EXIT_OK
from auto_fae.errors import BackendError

CASES = Path(__file__).resolve().parent.parent / "cases"

CASE = {
    "name": "cavity",
    "backend": "builtin",
    "model": {"type": "cavity", "length": 1.0, "height": 1.0},
    "fluid": {"density": 1.0, "reynolds": 100.0},
    "boundary": {"lid_velocity": 1.0},
    "mesh": {"nx": 16, "ny": 16},
    "solve": {"max_iterations": 2000, "tolerance": 1.0e-6},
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


def _runs(tmp_path):
    return [path for path in (tmp_path / "runs").iterdir() if path.is_dir()]


def test_single_case_writes_flow_metrics_and_all_four_figures(case_file, tmp_path):
    summary = run_study(load_study(case_file), outdir=tmp_path / "runs")

    assert summary.n_failed == 0
    result = summary.results.results[0]
    assert result.metrics["converged"] == 1.0
    assert result.metrics["reynolds"] == pytest.approx(100.0)
    assert result.metrics["mass_imbalance"] < 1e-12
    assert result.metrics["u_min_centreline"] < 0.0

    case_dir = summary.run_dir / "cases" / "cavity"
    for figure in ("velocity_streamlines", "pressure", "residuals", "centrelines"):
        assert (case_dir / f"{figure}.png").is_file()
    assert (summary.run_dir / "report.html").is_file()


def test_reynolds_sweep_produces_one_case_per_value_with_charts(tmp_path):
    path = _write_study(tmp_path, {"name": "re_sweep",
                                   "parameters": {"fluid.reynolds": [100.0, 400.0]}})

    summary = run_study(load_study(path), outdir=tmp_path / "runs")

    frame = summary.dataframe()
    assert list(frame["reynolds"]) == pytest.approx([100.0, 400.0])
    assert summary.charts, "expected sweep charts"
    assert any("u_min_centreline" in key for key in summary.charts)

    vortex_y = list(frame["vortex_y"])
    assert vortex_y[1] < vortex_y[0], "the vortex must drop as Re grows"


def test_non_converged_case_is_reported_as_failed_but_keeps_its_figures(tmp_path):
    case = {**CASE, "solve": {"max_iterations": 3, "tolerance": 1e-12}}
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case), encoding="utf-8")

    summary = run_study(load_study(path), outdir=tmp_path / "runs")

    assert summary.n_failed == 1
    failure = summary.results.failed[0]
    assert "not converged after 3 iterations" in failure.message
    assert "residuals" in failure.artifacts          # residual plot survives for diagnosis
    report = (summary.run_dir / "report.html").read_text(encoding="utf-8")
    assert "失败工况" in report and "residuals.png" in report


def test_field_data_can_be_exported_for_further_analysis(tmp_path):
    import numpy as np

    case = {**CASE, "outputs": {"contours": False, "field_data": True}}
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case), encoding="utf-8")

    summary = run_study(load_study(path), outdir=tmp_path / "runs", make_report=False)

    data = np.load(summary.run_dir / "cases" / "cavity" / "field.npz")
    assert data["u"].shape == (16, 16)
    assert data["stream_function"].shape == (17, 17)
    assert data["residual_history"].shape[1] == 4


def test_parallel_workers_match_the_sequential_answers(tmp_path):
    path = _write_study(tmp_path, {"name": "parallel",
                                   "parameters": {"fluid.reynolds": [100.0, 200.0]}})
    study = load_study(path)

    sequential = run_study(study, outdir=tmp_path / "seq", workers=1, make_report=False)
    parallel = run_study(study, outdir=tmp_path / "par", workers=2, make_report=False)

    key = "u_min_centreline"
    assert [r.metrics[key] for r in parallel.results.results] == pytest.approx(
        [r.metrics[key] for r in sequential.results.results]
    )


def test_fluent_backend_points_at_the_worked_script():
    backend = create_backend("fluent")

    with pytest.raises(BackendError, match="fluent_mixing_elbow.py"):
        backend.solve(None, Path("."))


def test_unknown_cfd_backend_is_rejected():
    with pytest.raises(BackendError, match="unknown CFD backend"):
        create_backend("openfoam")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def test_cli_run_writes_a_run_directory(case_file, tmp_path):
    assert main(["run", str(case_file), "-o", str(tmp_path / "runs")]) == EXIT_OK
    assert (_runs(tmp_path)[0] / "summary.csv").is_file()


def test_cli_set_overrides_the_mesh(case_file, tmp_path):
    main(["run", str(case_file), "-o", str(tmp_path / "runs"), "--set", "mesh.nx=8",
          "--set", "mesh.ny=8", "--no-report"])

    dumped = yaml.safe_load(
        (_runs(tmp_path)[0] / "cases" / "cavity" / "case.yaml").read_text(encoding="utf-8")
    )
    assert dumped["mesh"] == {"nx": 8, "ny": 8}


def test_cli_dry_run_lists_cases_with_their_reynolds_numbers(tmp_path, capsys):
    path = _write_study(tmp_path, {"name": "dry", "parameters": {"fluid.reynolds": [100.0, 400.0]}})

    assert main(["run", str(path), "-o", str(tmp_path / "runs"), "--dry-run"]) == EXIT_OK

    output = capsys.readouterr().out
    assert "2 case(s)" in output and "Re=400" in output
    assert not (tmp_path / "runs").exists()


def test_cli_reports_non_convergence_with_a_distinct_exit_code(tmp_path):
    case = {**CASE, "solve": {"max_iterations": 2, "tolerance": 1e-12}}
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case), encoding="utf-8")

    assert main(["run", str(path), "-o", str(tmp_path / "runs")]) == EXIT_CASE_FAILURES


def test_cli_rejects_an_invalid_case_file(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text("name: broken\nfluid: {density: 1.0}\n", encoding="utf-8")

    assert main(["run", str(path), "-o", str(tmp_path / "runs")]) == EXIT_ERROR


def test_cli_doctor_lists_the_backends(capsys):
    assert main(["doctor"]) == EXIT_OK
    assert "builtin : ready" in capsys.readouterr().out


def test_cli_init_copies_the_example_cases(tmp_path):
    assert main(["init", str(tmp_path / "cases")]) == EXIT_OK
    assert (tmp_path / "cases" / "cavity_re100.yaml").is_file()


@pytest.mark.parametrize(
    "name", ["cavity_re100.yaml", "cavity_re_sweep.yaml", "cavity_grid_convergence.yaml"]
)
def test_shipped_cases_are_valid(name, tmp_path):
    assert main(["run", str(CASES / name), "-o", str(tmp_path / "runs"), "--dry-run"]) == EXIT_OK
