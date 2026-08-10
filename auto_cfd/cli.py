"""Command line interface: ``autocfd run | report | doctor | init``."""

from __future__ import annotations

import argparse
import shutil
import sys
from importlib import import_module
from pathlib import Path
from typing import Sequence

import yaml

from auto_fae.cli import EXIT_CASE_FAILURES, EXIT_ERROR, EXIT_OK, _configure_logging
from auto_fae.errors import AutoFaeError, ConfigError
from auto_fae.report import write_report
from auto_fae.runner import load_run
from auto_fae.study import StudySpec, apply_overrides

from . import __version__
from .backends import BACKENDS, FLUENT_SCRIPT
from .runner import load_study, run_study

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(getattr(args, "verbose", False))
    try:
        return args.handler(args)
    except AutoFaeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover
        return EXIT_ERROR


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autocfd",
        description="Automated CFD runs: one YAML in, converged cases + charts + report out.",
    )
    parser.add_argument("--version", action="version", version=f"auto-cfd {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="run a CFD case or parameter study")
    run.add_argument("file", help="case or study YAML file")
    run.add_argument("-o", "--outdir", default="runs", help="parent directory for run folders")
    run.add_argument("--backend", choices=BACKENDS, help="override the YAML backend")
    run.add_argument("--workers", type=int, default=1, help="parallel processes (builtin only)")
    run.add_argument("--set", dest="overrides", action="append", default=[],
                     metavar="PATH=VALUE", help="override a field, e.g. --set mesh.nx=128")
    run.add_argument("--no-report", action="store_true", help="skip the HTML report")
    run.add_argument("--dry-run", action="store_true", help="list the expanded cases and exit")
    run.add_argument("-v", "--verbose", action="store_true")
    run.set_defaults(handler=_cmd_run)

    report = subparsers.add_parser("report", help="rebuild report.html for a finished run")
    report.add_argument("run_dir")
    report.add_argument("-v", "--verbose", action="store_true")
    report.set_defaults(handler=_cmd_report)

    doctor = subparsers.add_parser("doctor", help="check the environment and solver availability")
    doctor.add_argument("-v", "--verbose", action="store_true")
    doctor.set_defaults(handler=_cmd_doctor)

    init = subparsers.add_parser("init", help="copy the example case files into a directory")
    init.add_argument("directory", nargs="?", default="cases")
    init.add_argument("-v", "--verbose", action="store_true")
    init.set_defaults(handler=_cmd_init)

    return parser


def _cmd_run(args: argparse.Namespace) -> int:
    study = load_study(args.file)
    if args.overrides:
        study = _with_overrides(study, args.overrides)
    if args.workers < 1:
        raise ConfigError("--workers must be >= 1")

    if args.dry_run:
        cases = study.expand()
        print(f"study '{study.name}' -> {len(cases)} case(s)")
        for index, case in enumerate(cases, start=1):
            params = ", ".join(f"{k}={v}" for k, v in case.parameters.items()) or "-"
            print(
                f"  {index:>3}. {case.spec.name}  [{args.backend or case.spec.backend}]  "
                f"Re={case.spec.reynolds:.4g}  {case.spec.mesh.nx}x{case.spec.mesh.ny}  {params}"
            )
        return EXIT_OK

    summary = run_study(
        study, outdir=args.outdir, backend=args.backend, workers=args.workers,
        make_report=not args.no_report,
    )
    print(f"\nresults : {summary.files.get('csv', summary.run_dir)}")
    if "report" in summary.files:
        print(f"report  : {summary.files['report']}")
    return EXIT_CASE_FAILURES if summary.n_failed else EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    print(write_report(load_run(args.run_dir)))
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace) -> int:
    print(f"auto-cfd {__version__}")
    print(f"python   {sys.version.split()[0]}  ({sys.executable})")

    ok = True
    for package in ("numpy", "scipy", "pandas", "matplotlib", "yaml"):
        ok &= _report_package(package)
    pyfluent = _report_package("ansys.fluent.core", optional=True)

    print("\nbackends:")
    print("  builtin : ready (SIMPLE, steady incompressible, lid-driven cavity)")
    if pyfluent:
        print(f"  fluent  : PyFluent installed — run 'python {FLUENT_SCRIPT}'")
    else:
        print("  fluent  : not available — pip install ansys-fluent-core (needs a licensed Fluent)")
    return EXIT_OK if ok else EXIT_ERROR


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory)
    target.mkdir(parents=True, exist_ok=True)
    if not CASES_DIR.is_dir():
        raise AutoFaeError(f"example cases not found: {CASES_DIR}")
    for item in sorted(CASES_DIR.glob("*.yaml")):
        shutil.copy2(item, target / item.name)
        print(f"wrote {target / item.name}")
    return EXIT_OK


def _with_overrides(study: StudySpec, overrides: Sequence[str]) -> StudySpec:
    parsed = {}
    for item in overrides:
        if "=" not in item:
            raise ConfigError(f"--set expects PATH=VALUE, got {item!r}")
        path, _, raw = item.partition("=")
        parsed[path.strip()] = yaml.safe_load(raw)
    return StudySpec(
        name=study.name, base=apply_overrides(study.base, parsed),
        parameters=study.parameters, mode=study.mode, source=study.source,
        case_factory=study.case_factory,
    )


def _report_package(name: str, *, optional: bool = False) -> bool:
    try:
        module = import_module(name)
    except ImportError:
        print(f"  {name:<18} MISSING{' (optional)' if optional else ''}")
        return False
    print(f"  {name:<18} {getattr(module, '__version__', '?')}")
    return True


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
