"""auto-cfd: script-driven, reproducible CFD - the PyFluent workflow, in code.

Two ways to compute the same physics:

* ``builtin`` - a steady incompressible SIMPLE solver (staggered finite volume)
  written in NumPy/SciPy. No license, verified against the Ghia et al. (1982)
  lid-driven cavity benchmark.
* ``fluent``  - Ansys Fluent through PyFluent, driven by the worked script in
  ``fluent/fluent_mixing_elbow.py`` (see CFD_USAGE.md for deployment).

Typical use::

    from auto_cfd import load_study, run_study

    summary = run_study(load_study("cases/cavity_re_sweep.yaml"), workers=3)
    print(summary.dataframe()[["case", "reynolds", "u_min_centreline"]])
"""

from __future__ import annotations

__version__ = "0.1.0"

from .backends import BACKENDS, BuiltinCfdBackend, create_backend
from .config import CfdCaseSpec, load_case
from .grid import StaggeredGrid
from .postprocess import summarise
from .runner import load_study, run_study
from .simple import Solution, solve_cavity

__all__ = [
    "BACKENDS",
    "BuiltinCfdBackend",
    "CfdCaseSpec",
    "Solution",
    "StaggeredGrid",
    "__version__",
    "create_backend",
    "load_case",
    "load_study",
    "run_study",
    "solve_cavity",
    "summarise",
]
