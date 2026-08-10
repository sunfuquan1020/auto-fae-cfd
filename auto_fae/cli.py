"""Command line interface: ``autofae run | report | doctor | init``."""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from importlib import import_module
from pathlib import Path
from typing import Any, Sequence

import yaml

from . import __version__
from .config import CaseSpec
from .errors import AutoFaeError, ConfigError
from .report import write_report
from .runner import load_run, run_study
from .study import StudySpec, apply_overrides, load_study

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CASE_FAILURES = 2

logger = logging.getLogger("auto_fae")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(getattr(args, "verbose", False))
    try:
        return args.handler(args)
    except AutoFaeError as exc:
        logger.error("%s", exc)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover
        logger.error("interrupted")
        return EXIT_ERROR


# --------------------------------------------------------------------------
# parser
# --------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autofae",
        description="Automated FEA runs: one YAML in, solved cases + charts + report out.",
    )
    parser.add_argument("--version", action="version", version=f"auto-fae {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="run a case or a parameter study")
    run.add_argument("file", help="case or study YAML file")
    run.add_argument("-o", "--outdir", default="runs", help="parent directory for run folders")
    run.add_argument("--backend", choices=("builtin", "mapdl"), help="override the YAML backend")
    run.add_argument("--workers", type=int, default=1, help="parallel processes (builtin only)")
    run.add_argument("--set", dest="overrides", action="append", default=[],
                     metavar="PATH=VALUE", help="override a field, e.g. --set model.thickness=6")
    run.add_argument("--no-report", action="store_true", help="skip the HTML report")
    run.add_argument("--dry-run", action="store_true", help="list the expanded cases and exit")
    run.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    run.set_defaults(handler=_cmd_run)

    report = subparsers.add_parser("report", help="rebuild report.html for a finished run")
    report.add_argument("run_dir", help="a directory produced by 'autofae run'")
    report.add_argument("-v", "--verbose", action="store_true")
    report.set_defaults(handler=_cmd_report)

    doctor = subparsers.add_parser("doctor", help="check the environment and solver availability")
    doctor.add_argument("-v", "--verbose", action="store_true")
    doctor.set_defaults(handler=_cmd_doctor)

    init = subparsers.add_parser("init", help="copy the example YAML files into a directory")
    init.add_argument("directory", nargs="?", default="examples", help="target directory")
    init.add_argument("-v", "--verbose", action="store_true")
    init.set_defaults(handler=_cmd_init)

    return parser


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
        stream=sys.stdout,
        force=True,
    )


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def _cmd_run(args: argparse.Namespace) -> int:
    study = load_study(args.file)
    if args.overrides:
        study = _with_overrides(study, args.overrides)
    if args.workers < 1:
        raise ConfigError("--workers must be >= 1")

    if args.dry_run:
        return _print_cases(study, args.backend)

    summary = run_study(
        study,
        outdir=args.outdir,
        backend=args.backend,
        workers=args.workers,
        make_report=not args.no_report,
    )
    print(f"\nresults : {summary.files.get('csv', summary.run_dir)}")
    if "report" in summary.files:
        print(f"report  : {summary.files['report']}")
    return EXIT_CASE_FAILURES if summary.n_failed else EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    summary = load_run(args.run_dir)
    path = write_report(summary)
    print(path)
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace) -> int:
    print(f"auto-fae {__version__}")
    print(f"python   {sys.version.split()[0]}  ({sys.executable})")

    ok = True
    for package in ("numpy", "scipy", "pandas", "matplotlib", "yaml"):
        ok &= _report_package(package, required=True)
    pymapdl_ok = _report_package("ansys.mapdl.core", required=False)

    print("\nbackends:")
    print("  builtin : ready (no license needed, linear static plane stress)")
    if pymapdl_ok:
        print("  mapdl   : PyMAPDL installed —", _describe_ansys())
    else:
        print("  mapdl   : not available — pip install ansys-mapdl-core")
    return EXIT_OK if ok else EXIT_ERROR


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory)
    target.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent.parent / "examples"
    if not source.is_dir():
        raise AutoFaeError(f"examples directory not found next to the package: {source}")
    for item in sorted(source.glob("*.yaml")):
        shutil.copy2(item, target / item.name)
        print(f"wrote {target / item.name}")
    return EXIT_OK


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _with_overrides(study: StudySpec, overrides: Sequence[str]) -> StudySpec:
    parsed: dict[str, Any] = {}
    for item in overrides:
        if "=" not in item:
            raise ConfigError(f"--set expects PATH=VALUE, got {item!r}")
        path, _, raw = item.partition("=")
        parsed[path.strip()] = yaml.safe_load(raw)
    base = apply_overrides(study.base, parsed)
    return StudySpec(
        name=study.name, base=base, parameters=study.parameters,
        mode=study.mode, source=study.source,
    )


def _print_cases(study: StudySpec, backend: str | None) -> int:
    cases = study.expand()
    print(f"study '{study.name}' -> {len(cases)} case(s)")
    for index, case in enumerate(cases, start=1):
        spec: CaseSpec = case.spec
        params = ", ".join(f"{key}={value}" for key, value in case.parameters.items()) or "-"
        print(f"  {index:>3}. {spec.name}  [{backend or spec.backend}]  {params}")
    return EXIT_OK


def _report_package(name: str, *, required: bool) -> bool:
    try:
        module = import_module(name)
    except ImportError:
        print(f"  {name:<18} MISSING{'' if required else ' (optional)'}")
        return False
    version = getattr(module, "__version__", "?")
    print(f"  {name:<18} {version}")
    return True


def _describe_ansys() -> str:
    try:
        from ansys.tools.path import get_available_ansys_installations

        installations = get_available_ansys_installations()
    except Exception:
        return "could not query local Ansys installations (remote 'connect' mode still works)"
    if not installations:
        return "no local Ansys installation found (use backend_options.mode: connect)"
    return "local installations: " + ", ".join(str(key) for key in sorted(installations))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
