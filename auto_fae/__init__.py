"""auto-fae: script-driven, reproducible finite element analysis.

The workflow mirrors what PyFluent does for CFD, applied to structural FEA:

    launch/connect solver -> build model -> materials -> BCs & loads
    -> solve -> extract metrics -> sweep parameters -> charts + report

Two backends share one YAML schema:

* ``builtin`` - NumPy/SciPy linear-static plane-stress solver. No license, runs
  anywhere, used for screening and for the test suite.
* ``mapdl``   - Ansys Mechanical APDL through PyMAPDL, for production runs.

Typical use::

    from auto_fae import load_study, run_study

    summary = run_study(load_study("examples/bracket_sweep.yaml"))
    print(summary.dataframe())
"""

from __future__ import annotations

__version__ = "0.1.0"

from .backends import BACKENDS, create_backend
from .config import CaseSpec, MaterialSpec, load_case
from .errors import AutoFaeError, BackendError, ConfigError, MeshError, SolveError
from .results import ResultSet
from .runner import RunSummary, load_run, run_study
from .study import StudySpec, load_study

__all__ = [
    "AutoFaeError",
    "BACKENDS",
    "BackendError",
    "CaseSpec",
    "ConfigError",
    "MaterialSpec",
    "MeshError",
    "ResultSet",
    "RunSummary",
    "SolveError",
    "StudySpec",
    "__version__",
    "create_backend",
    "load_case",
    "load_run",
    "load_study",
    "run_study",
]
