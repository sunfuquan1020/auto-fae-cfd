# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Two simulation-automation applications that share one orchestration layer:

| Package | Domain | Production solver | License-free solver |
| --- | --- | --- | --- |
| `auto_fae` | structural FEA | Ansys MAPDL via PyMAPDL | linear-static plane stress (Q4) |
| `auto_cfd` | CFD | Ansys Fluent via PyFluent (standalone script) | steady incompressible SIMPLE |

The technical approach comes from the PyFluent article in the repo root: replace GUI clicking with
declarative YAML + batch sweeps. Each domain ships a built-in solver so the whole pipeline runs and
is testable without a commercial license.

## Commands

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .            # installs the `autofae` and `autocfd` entry points
pytest                      # 109 tests, all offline (~25 s; the CFD physics tests dominate)
pytest tests/test_cfd_solver.py::test_solution_satisfies_continuity_to_machine_precision
pytest tests/test_solver.py -k cantilever
```

```bash
autofae doctor              # environment + backend availability
autofae run examples/bracket_sweep.yaml --workers 4
autocfd run cases/cavity_re_sweep.yaml --workers 3
autocfd run cases/cavity_re100.yaml --set mesh.nx=128 --dry-run
python fluent/fluent_mixing_elbow.py --dry-run
```

Exit codes for both CLIs: `0` ok, `1` config/environment error, `2` some cases failed.
`--dry-run` expands and validates a study without solving — use it after touching config or study code.

## Architecture

Data flow, identical for both domains:

```
YAML ─► StudySpec ─► expand (dotted-path overrides) ─► CaseSpec[] ─► Backend.solve
     ─► CaseResult[] ─► ResultSet (pandas) ─► summary.csv / charts / report.html
```

`auto_fae/runner.py` owns all of it (run directories, parallel workers, CSV/JSON, sweep charts,
HTML report). `auto_cfd` does **not** duplicate this — it injects four seams into the same
`run_study`: `case_factory` (via `StudySpec`), `backend_factory`, `case_loader`, `chart_metrics`.
See `auto_cfd/runner.py`; it is ~40 lines for that reason. Keep new domain code inside these seams
rather than forking the runner.

Other shared pieces: `auto_fae/validation.py` (field validators used by both schemas),
`auto_fae/results.py`, `auto_fae/report.py`, `auto_fae/study.py`.

### Backends

`auto_fae/backends/base.py` defines the contract: `solve(case, workdir) -> CaseResult`, plus
`close()` for session teardown. A study creates **one** backend and reuses it across cases —
MAPDL/Fluent sessions are expensive and license-bound, so never launch per case.

The runner catches `AutoFaeError` per case and records a failed `CaseResult`, so a bad case never
kills a batch. Backends should raise typed errors (`SolveError`, `MeshError`, `BackendError`) with
actionable text rather than returning failure themselves — except for physics-level non-convergence,
where `auto_cfd` returns `status=failed` *with* its metrics and figures intact (a diverged run is
diagnosed from its residual plot).

`--workers > 1` is rejected for anything but the builtin backends. Worker processes reload the
dumped `case.yaml` and rebuild the backend, so anything passed into `_solve_worker` must be
picklable (module-level factories only).

### Unit systems (most common source of wrong answers)

- `auto_fae`: **mm-N-MPa**, density in kg/m³ (converted only for reported mass). See `auto_fae/units.py`.
- `auto_cfd`: **SI** (m, m/s, kg/m³, Pa·s, Pa).

### Config schemas

Frozen dataclasses with `from_mapping(data, ctx)` classmethods, strict unknown-key rejection, and
error messages that name the field path. Validation happens at *expansion* time, so a typo in a
200-case sweep fails before the first solve. Specs are never mutated; sweeps apply dotted-path
overrides to the raw mapping (`study.apply_override`, supports list indices like `loads.0.fy`) and
re-validate.

### Built-in solvers — assembly invariant

Both solvers assemble a sparse system over an *interior* unknown block; boundary values are never
unknowns. Coefficients linking to a boundary stay in `aP` while the neighbour's contribution folds
into the source (it is zero for the no-slip / fixed-edge cases used here). This is why
`_five_point` (CFD) and the FEA assembly only emit matrix entries for in-block neighbours —
changing that convention breaks both boundary handling and the residual computation.

`auto_cfd/simple.py` specifics worth knowing before editing:

- Staggered (MAC) layout: `u` is `(nx+1, ny)`, `v` is `(nx, ny+1)`, `p` is `(nx, ny)`.
  Off-by-one index errors here silently produce plausible-but-wrong flow fields.
- Convection is implicit first-order upwind plus an explicit deferred correction toward central
  differencing (`blending`); `scheme: upwind` sets blending to 0.
- The inner linear-solver tolerance is derived from the outer one
  (`INNER_TOLERANCE_FACTOR`). If it is loosened, the outer scaled residuals stall on the inner
  solver's error floor and the run looks non-convergent when it is not.
- Pressure correction pins cell (0,0) because the all-Neumann system is singular.

## Testing conventions

Tests are behaviour-named and verify physics, not implementation:

- FEA: Timoshenko beam deflection, σ=F/A under uniform tension, reaction/load balance, monotone mesh
  convergence, hole stress concentration.
- CFD: machine-precision continuity, Stokes-limit symmetry, mesh convergence, agreement with the
  Ghia et al. (1982) cavity benchmark (`auto_cfd/reference.py`), upwind vs central diffusivity.

Tolerances encode discretisation error on the small grids used in tests — when a physics test fails,
suspect the change, not the tolerance. Commercial-solver backends are covered by a recording fake
(`tests/test_mapdl_backend.py`) that asserts APDL command order and metric extraction.

## Verification status (do not overstate)

- Built-in FEA and CFD solvers: verified against closed-form/benchmark results in this repo.
- MAPDL backend: command sequence covered by the fake only — never run against a licensed Ansys.
- `fluent/fluent_mixing_elbow.py`: syntax and `--dry-run` only. PyFluent settings-API names shift
  between versions, which is why every step is wrapped by `@step("…")` to report exactly which call
  failed. Keep that pattern for new Fluent steps.

## Conventions

- Code, docstrings and comments in English; user-facing docs (`README.md`, `USAGE.md`,
  `CFD_USAGE.md`) and YAML comments in Chinese.
- Matplotlib figure text must be English — the default font has no CJK glyphs and renders tofu.
  Chinese belongs in the HTML report, which uses system fonts.
- Reports are self-contained: relative image paths, inline CSS, light/dark aware. New artifact keys
  need a label in `report.ARTIFACT_LABELS`.
- `runs/` is generated output and gitignored; never commit it.
