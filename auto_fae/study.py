"""Parameter studies: one base case + a sweep table -> N validated cases.

This is the ``for`` loop from the PyFluent article, made declarative: instead of
clicking through 20 load cases you list the parameter values once and the
runner walks them.
"""

from __future__ import annotations

import copy
import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .config import CaseSpec, load_yaml
from .errors import ConfigError

SWEEP_MODES = ("grid", "zip")
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._=+-]+")

#: Builds a validated case object from a raw mapping. Swapping it is how the
#: CFD package (auto_cfd) reuses this sweep machinery with its own schema.
CaseFactory = Callable[[Mapping[str, Any], str], Any]


@dataclass(frozen=True)
class ResolvedCase:
    """A case ready to run, plus the sweep values that produced it."""

    spec: Any
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StudySpec:
    """A base case mapping plus the parameter table to expand over it."""

    name: str
    base: dict[str, Any]
    parameters: dict[str, list[Any]] = field(default_factory=dict)
    mode: str = "grid"
    source: str = "<inline>"
    case_factory: CaseFactory | None = None

    def build_case(self, mapping: Mapping[str, Any], ctx: str) -> Any:
        factory = self.case_factory or CaseSpec.from_mapping
        return factory(mapping, ctx)

    def expand(self) -> list[ResolvedCase]:
        return expand_study(self)


# --------------------------------------------------------------------------
# dotted-path overrides
# --------------------------------------------------------------------------
def apply_override(data: Mapping[str, Any], path: str, value: Any) -> dict[str, Any]:
    """Return a copy of ``data`` with ``path`` set to ``value``.

    ``path`` is dot separated and may index into lists: ``loads.0.fy``.
    """
    keys = [key for key in str(path).split(".") if key]
    if not keys:
        raise ConfigError(f"override path {path!r} is empty")

    result = copy.deepcopy(dict(data))
    node: Any = result
    trail: list[str] = []
    for key in keys[:-1]:
        trail.append(key)
        node = _descend(node, key, path, trail)
    _assign(node, keys[-1], value, path)
    return result


def _descend(node: Any, key: str, path: str, trail: list[str]) -> Any:
    where = ".".join(trail)
    if isinstance(node, list):
        index = _as_index(key, path)
        if not 0 <= index < len(node):
            raise ConfigError(f"override {path!r}: index {index} out of range at '{where}'")
        return node[index]
    if isinstance(node, dict):
        if key not in node or node[key] is None:
            node[key] = {}
        return node[key]
    raise ConfigError(f"override {path!r}: cannot descend into '{where}' ({type(node).__name__})")


def _assign(node: Any, key: str, value: Any, path: str) -> None:
    if isinstance(node, list):
        index = _as_index(key, path)
        if not 0 <= index < len(node):
            raise ConfigError(f"override {path!r}: index {index} out of range")
        node[index] = value
    elif isinstance(node, dict):
        node[key] = value
    else:
        raise ConfigError(f"override {path!r}: cannot set a key on {type(node).__name__}")


def _as_index(key: str, path: str) -> int:
    try:
        return int(key)
    except ValueError:
        raise ConfigError(f"override {path!r}: '{key}' is not a valid list index") from None


def apply_overrides(data: Mapping[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    """Apply every ``path -> value`` override in order."""
    result = dict(data)
    for path, value in overrides.items():
        result = apply_override(result, path, value)
    return result


# --------------------------------------------------------------------------
# study loading / expansion
# --------------------------------------------------------------------------
def load_study(path: str | Path, case_factory: CaseFactory | None = None) -> StudySpec:
    """Load a study file, or wrap a plain case file as a single-case study."""
    path = Path(path)
    raw = load_yaml(path)

    if "study" not in raw:
        name = str(raw.get("name") or path.stem)
        return StudySpec(name=name, base=raw, source=str(path), case_factory=case_factory)

    study = raw["study"] or {}
    if not isinstance(study, Mapping):
        raise ConfigError(f"{path}: 'study' must be a mapping")
    unknown = sorted(set(study) - {"name", "mode", "parameters"})
    if unknown:
        raise ConfigError(f"{path}: unknown field(s) in 'study': {unknown}")

    base = _load_base(raw, path)
    mode = str(study.get("mode", "grid")).lower()
    if mode not in SWEEP_MODES:
        raise ConfigError(f"{path}: study.mode must be one of {list(SWEEP_MODES)}, got {mode!r}")

    parameters = _load_parameters(study.get("parameters"), path)
    if mode == "zip" and parameters:
        lengths = {len(values) for values in parameters.values()}
        if len(lengths) > 1:
            raise ConfigError(
                f"{path}: study.mode 'zip' requires equal-length value lists, got {sorted(lengths)}"
            )

    return StudySpec(
        name=str(study.get("name") or base.get("name") or path.stem),
        base=base,
        parameters=parameters,
        mode=mode,
        source=str(path),
        case_factory=case_factory,
    )


def _load_base(raw: Mapping[str, Any], path: Path) -> dict[str, Any]:
    if "case" in raw and "base" in raw:
        raise ConfigError(f"{path}: use either 'case' (inline) or 'base' (file), not both")
    if "case" in raw:
        case = raw["case"]
        if not isinstance(case, Mapping):
            raise ConfigError(f"{path}: 'case' must be a mapping")
        return copy.deepcopy(dict(case))
    if "base" in raw:
        base_path = Path(str(raw["base"]))
        if not base_path.is_absolute():
            base_path = path.parent / base_path
        return load_yaml(base_path)
    raise ConfigError(f"{path}: a study needs 'case' (inline) or 'base' (path to a case file)")


def _load_parameters(raw: Any, path: Path) -> dict[str, list[Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise ConfigError(f"{path}: study.parameters must be a mapping of path -> values")
    parameters: dict[str, list[Any]] = {}
    for key, values in raw.items():
        if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
            raise ConfigError(f"{path}: study.parameters.{key} must be a list of values")
        if not values:
            raise ConfigError(f"{path}: study.parameters.{key} is empty")
        parameters[str(key)] = list(values)
    return parameters


def expand_study(study: StudySpec) -> list[ResolvedCase]:
    """Expand the parameter table into validated :class:`CaseSpec` objects."""
    base_name = str(study.base.get("name") or study.name)

    if not study.parameters:
        spec = study.build_case({**study.base, "name": base_name}, study.source)
        return [ResolvedCase(spec=spec, parameters={})]

    keys = list(study.parameters)
    combos = _combinations(study, keys)

    cases: list[ResolvedCase] = []
    used: set[str] = set()
    for combo in combos:
        overrides = dict(zip(keys, combo))
        raw = apply_overrides(study.base, overrides)
        raw["name"] = _unique(f"{base_name}__{_suffix(overrides)}", used)
        ctx = f"{study.source} [{raw['name']}]"
        cases.append(ResolvedCase(spec=study.build_case(raw, ctx), parameters=overrides))
    return cases


def _combinations(study: StudySpec, keys: list[str]) -> Iterable[tuple[Any, ...]]:
    value_lists = [study.parameters[key] for key in keys]
    if study.mode == "grid":
        return list(itertools.product(*value_lists))
    return [tuple(values) for values in zip(*value_lists)]


def _suffix(overrides: Mapping[str, Any]) -> str:
    parts = [f"{path.split('.')[-1]}={format_value(value)}" for path, value in overrides.items()]
    return _UNSAFE_NAME.sub("_", "_".join(parts))


def format_value(value: Any) -> str:
    """Compact, filesystem-safe rendering of a sweep value."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _unique(name: str, used: set[str]) -> str:
    candidate, index = name, 2
    while candidate in used:
        candidate, index = f"{name}_{index}", index + 1
    used.add(candidate)
    return candidate
