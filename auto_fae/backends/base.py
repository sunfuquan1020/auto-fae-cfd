"""Backend interface shared by the built-in solver and Ansys MAPDL.

A backend receives a validated :class:`~auto_fae.config.CaseSpec` and a working
directory, and returns metrics plus any artifacts it wrote. Keeping the
contract this narrow is what lets the same YAML run on a laptop (built-in) and
on a solver machine (MAPDL).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import CaseSpec

STATUS_OK = "ok"
STATUS_FAILED = "failed"


@dataclass(frozen=True)
class CaseResult:
    """Outcome of a single analysis."""

    name: str
    backend: str
    status: str
    metrics: dict[str, float] = field(default_factory=dict)
    artifacts: dict[str, str] = field(default_factory=dict)
    parameters: dict[str, Any] = field(default_factory=dict)
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "backend": self.backend,
            "status": self.status,
            "parameters": dict(self.parameters),
            "metrics": dict(self.metrics),
            "artifacts": dict(self.artifacts),
            "message": self.message,
        }

    def with_parameters(self, parameters: dict[str, Any]) -> "CaseResult":
        return CaseResult(
            name=self.name,
            backend=self.backend,
            status=self.status,
            metrics=dict(self.metrics),
            artifacts=dict(self.artifacts),
            parameters=dict(parameters),
            message=self.message,
        )


class Backend(ABC):
    """Solver adapter."""

    #: registry key used in YAML (``backend: builtin``)
    name: str = "base"

    @abstractmethod
    def solve(self, case: CaseSpec, workdir: Path) -> CaseResult:
        """Run one case, writing artifacts into ``workdir``."""

    def close(self) -> None:
        """Release solver resources. Safe to call more than once."""

    def __enter__(self) -> "Backend":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
