"""Exception types for auto-fae.

Every failure surfaces as one of these, so the CLI can print an actionable
message instead of a raw traceback.
"""

from __future__ import annotations


class AutoFaeError(Exception):
    """Base class for all auto-fae errors."""


class ConfigError(AutoFaeError):
    """Raised when a YAML case/study file is malformed or incomplete."""


class MeshError(AutoFaeError):
    """Raised when a mesh cannot be built (bad geometry or mesh size)."""


class SolveError(AutoFaeError):
    """Raised when the analysis cannot be solved (singular matrix, etc.)."""


class BackendError(AutoFaeError):
    """Raised when a solver backend is unavailable or misconfigured."""
