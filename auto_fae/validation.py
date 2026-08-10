"""Small YAML validation helpers shared by the FEA and CFD schemas.

Every message names the offending field path, so a typo in a 200-case sweep is
reported before the first solve rather than after the last one.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .errors import ConfigError


def as_mapping(value: Any, ctx: str) -> dict[str, Any]:
    """Coerce ``value`` to a dict; ``None`` becomes an empty dict."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ConfigError(f"{ctx}: expected a mapping, got {type(value).__name__}")
    return dict(value)


def number(data: Mapping[str, Any], key: str, ctx: str, *, default: Any = None,
           positive: bool = False, required: bool = True) -> float | None:
    """Read a numeric field, with optional default and positivity check."""
    if key not in data or data[key] is None:
        if required and default is None:
            raise ConfigError(f"{ctx}: missing required field '{key}'")
        return default
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{ctx}.{key}: expected a number, got {value!r}")
    value = float(value)
    if positive and value <= 0:
        raise ConfigError(f"{ctx}.{key}: must be > 0, got {value}")
    return value


def choice(data: Mapping[str, Any], key: str, ctx: str, options: Sequence[str],
           default: str | None = None) -> str:
    """Read a lower-cased enum field restricted to ``options``."""
    value = data.get(key, default)
    if value is None:
        raise ConfigError(f"{ctx}: missing required field '{key}'")
    value = str(value).lower()
    if value not in options:
        raise ConfigError(f"{ctx}.{key}: expected one of {list(options)}, got {value!r}")
    return value


def reject_unknown_keys(data: Mapping[str, Any], allowed: Sequence[str], ctx: str) -> None:
    """Fail on misspelled or unsupported fields, listing what is allowed."""
    extra = sorted(set(data) - set(allowed))
    if extra:
        raise ConfigError(f"{ctx}: unknown field(s) {extra}; allowed: {sorted(allowed)}")
