"""CLI behaviour: exit codes, overrides, dry runs, report rebuild, init."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from auto_fae.cli import EXIT_CASE_FAILURES, EXIT_ERROR, EXIT_OK, main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

CASE = {
    "name": "cli_plate",
    "model": {"type": "plate", "length": 100.0, "height": 20.0, "thickness": 5.0},
    "mesh": {"size": 5.0},
    "loads": [{"type": "force", "edge": "right", "fy": -500.0}],
}


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(CASE), encoding="utf-8")
    return path


def _runs(tmp_path):
    return [path for path in (tmp_path / "runs").iterdir() if path.is_dir()]


def test_run_writes_a_run_directory_and_exits_zero(case_file, tmp_path):
    code = main(["run", str(case_file), "-o", str(tmp_path / "runs")])

    assert code == EXIT_OK
    run_dir = _runs(tmp_path)[0]
    assert (run_dir / "summary.csv").is_file()
    assert (run_dir / "report.html").is_file()


def test_set_overrides_the_case_before_running(case_file, tmp_path):
    main(["run", str(case_file), "-o", str(tmp_path / "runs"), "--set", "model.thickness=12"])

    dumped = yaml.safe_load(
        (_runs(tmp_path)[0] / "cases" / "cli_plate" / "case.yaml").read_text(encoding="utf-8")
    )
    assert dumped["model"]["thickness"] == 12.0


def test_malformed_set_argument_is_rejected(case_file, tmp_path):
    assert main(["run", str(case_file), "-o", str(tmp_path / "runs"), "--set", "thickness"]) \
        == EXIT_ERROR


def test_dry_run_lists_cases_without_solving(tmp_path, capsys):
    path = tmp_path / "study.yaml"
    path.write_text(
        yaml.safe_dump({"study": {"name": "dry", "parameters": {"model.thickness": [4.0, 8.0]}},
                        "case": CASE}),
        encoding="utf-8",
    )

    code = main(["run", str(path), "-o", str(tmp_path / "runs"), "--dry-run"])

    assert code == EXIT_OK
    assert "2 case(s)" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_failed_cases_produce_a_distinct_exit_code(tmp_path):
    case = {**CASE, "model": {**CASE["model"], "hole": {"diameter": 2.0, "x": 50.0, "y": 10.0}}}
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case), encoding="utf-8")

    assert main(["run", str(path), "-o", str(tmp_path / "runs")]) == EXIT_CASE_FAILURES


def test_invalid_yaml_exits_with_the_error_code(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text("name: broken\nmodel: {type: plate}\n", encoding="utf-8")

    assert main(["run", str(path), "-o", str(tmp_path / "runs")]) == EXIT_ERROR


def test_report_command_rebuilds_the_html(case_file, tmp_path):
    main(["run", str(case_file), "-o", str(tmp_path / "runs"), "--no-report"])
    run_dir = _runs(tmp_path)[0]
    assert not (run_dir / "report.html").exists()

    assert main(["report", str(run_dir)]) == EXIT_OK
    assert (run_dir / "report.html").is_file()


def test_report_command_rejects_a_directory_that_is_not_a_run(tmp_path):
    assert main(["report", str(tmp_path)]) == EXIT_ERROR


def test_doctor_reports_the_environment(capsys):
    assert main(["doctor"]) == EXIT_OK

    output = capsys.readouterr().out
    assert "builtin : ready" in output
    assert "numpy" in output


def test_init_copies_the_examples(tmp_path):
    assert main(["init", str(tmp_path / "templates")]) == EXIT_OK

    copied = sorted(path.name for path in (tmp_path / "templates").glob("*.yaml"))
    assert "bracket.yaml" in copied


@pytest.mark.parametrize("name", ["bracket.yaml", "bracket_sweep.yaml", "mesh_convergence.yaml"])
def test_shipped_examples_are_valid(name, tmp_path):
    assert main(["run", str(EXAMPLES / name), "-o", str(tmp_path / "runs"), "--dry-run"]) == EXIT_OK
