"""Solver backend registry.

``builtin`` is imported eagerly (pure NumPy/SciPy); ``mapdl`` is imported lazily
so the package stays usable on a machine without PyMAPDL installed.
"""

from __future__ import annotations

from typing import Any, Callable

from ..errors import BackendError
from .base import STATUS_FAILED, STATUS_OK, Backend, CaseResult
from .builtin import BuiltinBackend

BACKENDS = ("builtin", "mapdl")


def _make_mapdl(options: dict[str, Any]) -> Backend:
    from .mapdl import MapdlBackend

    return MapdlBackend(options)


_FACTORIES: dict[str, Callable[[dict[str, Any]], Backend]] = {
    "builtin": lambda options: BuiltinBackend(),
    "mapdl": _make_mapdl,
}


def create_backend(name: str, options: dict[str, Any] | None = None) -> Backend:
    """Instantiate a backend by registry name."""
    key = str(name).lower()
    if key not in _FACTORIES:
        raise BackendError(f"unknown backend {name!r}; available: {list(BACKENDS)}")
    return _FACTORIES[key](dict(options or {}))


__all__ = [
    "BACKENDS",
    "Backend",
    "BuiltinBackend",
    "CaseResult",
    "STATUS_FAILED",
    "STATUS_OK",
    "create_backend",
]
