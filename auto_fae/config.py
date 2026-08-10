"""Case configuration: YAML mapping -> validated, immutable dataclasses.

The whole point of the tool is reproducibility, so a case is a frozen value
object. Nothing mutates a spec; overrides produce a new mapping which is then
re-validated (see :mod:`auto_fae.study`).
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .errors import ConfigError
from .validation import as_mapping as _mapping
from .validation import choice as _choice
from .validation import number as _number
from .validation import reject_unknown_keys as _unknown_keys

EDGES = ("left", "right", "top", "bottom")
MODEL_TYPES = ("plate", "cdb", "macro")
LOAD_TYPES = ("force", "pressure")
DEFAULT_MESH_SIZE_DIVISOR = 20.0


# --------------------------------------------------------------------------
# spec dataclasses
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Hole:
    """Circular through-hole, mm."""

    diameter: float
    x: float
    y: float

    @property
    def radius(self) -> float:
        return self.diameter / 2.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str) -> "Hole":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("diameter", "x", "y"), ctx)
        return cls(
            diameter=_number(data, "diameter", ctx, positive=True),
            x=_number(data, "x", ctx),
            y=_number(data, "y", ctx),
        )


@dataclass(frozen=True)
class ModelSpec:
    """Geometry source: a parametric plate, an imported mesh, or an APDL macro."""

    type: str = "plate"
    length: float | None = None
    height: float | None = None
    thickness: float | None = None
    hole: Hole | None = None
    file: str | None = None
    parameters: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "model") -> "ModelSpec":
        data = _mapping(data, ctx)
        _unknown_keys(
            data, ("type", "length", "height", "thickness", "hole", "file", "parameters"), ctx
        )
        model_type = _choice(data, "type", ctx, MODEL_TYPES, default="plate")
        hole_data = data.get("hole")
        hole = Hole.from_mapping(hole_data, f"{ctx}.hole") if hole_data else None

        if model_type == "plate":
            spec = cls(
                type=model_type,
                length=_number(data, "length", ctx, positive=True),
                height=_number(data, "height", ctx, positive=True),
                thickness=_number(data, "thickness", ctx, positive=True),
                hole=hole,
                parameters=_float_params(data.get("parameters"), f"{ctx}.parameters"),
            )
            spec.validate_plate(ctx)
            return spec

        file_ref = data.get("file")
        if not file_ref:
            raise ConfigError(f"{ctx}: model type '{model_type}' requires 'file'")
        return cls(
            type=model_type,
            thickness=_number(data, "thickness", ctx, positive=True, required=False),
            file=str(file_ref),
            parameters=_float_params(data.get("parameters"), f"{ctx}.parameters"),
        )

    def validate_plate(self, ctx: str = "model") -> None:
        if self.hole is None:
            return
        r = self.hole.radius
        inside = (
            r < self.hole.x < self.length - r and r < self.hole.y < self.height - r
        )
        if not inside:
            raise ConfigError(
                f"{ctx}.hole: hole (d={self.hole.diameter}, x={self.hole.x}, y={self.hole.y}) "
                f"must lie fully inside the {self.length}x{self.height} plate"
            )


def _float_params(data: Any, ctx: str) -> dict[str, float]:
    data = _mapping(data, ctx)
    out: dict[str, float] = {}
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{ctx}.{key}: expected a number, got {value!r}")
        out[str(key)] = float(value)
    return out


@dataclass(frozen=True)
class MaterialSpec:
    """Linear elastic isotropic material (mm-N-MPa)."""

    name: str = "steel"
    youngs_modulus: float = 210000.0
    poissons_ratio: float = 0.3
    density: float | None = None          # kg/m^3
    yield_strength: float | None = None   # MPa

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "material") -> "MaterialSpec":
        data = _mapping(data, ctx)
        _unknown_keys(
            data,
            ("name", "youngs_modulus", "poissons_ratio", "density", "yield_strength"),
            ctx,
        )
        nu = _number(data, "poissons_ratio", ctx, default=0.3, required=False)
        if not -1.0 < nu < 0.5:
            raise ConfigError(f"{ctx}.poissons_ratio: must be in (-1, 0.5), got {nu}")
        return cls(
            name=str(data.get("name", "steel")),
            youngs_modulus=_number(data, "youngs_modulus", ctx, default=210000.0,
                                   positive=True, required=False),
            poissons_ratio=nu,
            density=_number(data, "density", ctx, positive=True, required=False),
            yield_strength=_number(data, "yield_strength", ctx, positive=True, required=False),
        )


@dataclass(frozen=True)
class MeshSpec:
    """Target element edge length, mm."""

    size: float | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "mesh") -> "MeshSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("size",), ctx)
        return cls(size=_number(data, "size", ctx, positive=True, required=False))

    def resolved_size(self, reference_length: float) -> float:
        """Mesh size, defaulting to 1/20 of the model's reference length."""
        return self.size if self.size else reference_length / DEFAULT_MESH_SIZE_DIVISOR


@dataclass(frozen=True)
class BoundarySpec:
    """Fully fixed edges (all DOF constrained)."""

    fixed_edges: tuple[str, ...] = ("left",)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "boundary") -> "BoundarySpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("fixed_edge", "fixed_edges"), ctx)
        raw = data.get("fixed_edges", data.get("fixed_edge", "left"))
        edges = [raw] if isinstance(raw, str) else list(raw or [])
        if not edges:
            raise ConfigError(f"{ctx}: at least one fixed edge is required")
        normalised = []
        for edge in edges:
            edge = str(edge).lower()
            if edge not in EDGES:
                raise ConfigError(f"{ctx}: unknown edge {edge!r}; expected one of {list(EDGES)}")
            normalised.append(edge)
        return cls(fixed_edges=tuple(dict.fromkeys(normalised)))


@dataclass(frozen=True)
class LoadSpec:
    """A resultant force (N) or a normal pressure (MPa) applied to one edge."""

    type: str
    edge: str
    fx: float = 0.0
    fy: float = 0.0
    value: float = 0.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str) -> "LoadSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("type", "edge", "fx", "fy", "value"), ctx)
        load_type = _choice(data, "type", ctx, LOAD_TYPES, default="force")
        edge = _choice(data, "edge", ctx, EDGES)
        if load_type == "force":
            fx = _number(data, "fx", ctx, default=0.0, required=False)
            fy = _number(data, "fy", ctx, default=0.0, required=False)
            if fx == 0.0 and fy == 0.0:
                raise ConfigError(f"{ctx}: force load needs a non-zero 'fx' or 'fy'")
            return cls(type=load_type, edge=edge, fx=fx, fy=fy)
        value = _number(data, "value", ctx)
        if value == 0.0:
            raise ConfigError(f"{ctx}: pressure load needs a non-zero 'value'")
        return cls(type=load_type, edge=edge, value=value)


@dataclass(frozen=True)
class SolveSpec:
    """Solver controls. ``apdl`` holds extra APDL commands for the MAPDL backend."""

    analysis: str = "static"
    apdl: tuple[str, ...] = ()

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "solve") -> "SolveSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("analysis", "apdl"), ctx)
        analysis = _choice(data, "analysis", ctx, ("static",), default="static")
        apdl = data.get("apdl") or []
        if isinstance(apdl, str):
            apdl = [apdl]
        return cls(analysis=analysis, apdl=tuple(str(line) for line in apdl))


@dataclass(frozen=True)
class OutputSpec:
    """What each case writes to disk."""

    contours: bool = True
    field_data: bool = False

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "outputs") -> "OutputSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("contours", "field_data"), ctx)
        return cls(
            contours=bool(data.get("contours", True)),
            field_data=bool(data.get("field_data", False)),
        )


@dataclass(frozen=True)
class CaseSpec:
    """One fully specified analysis run."""

    name: str
    backend: str = "builtin"
    description: str = ""
    backend_options: dict[str, Any] = field(default_factory=dict)
    model: ModelSpec = field(default_factory=ModelSpec)
    mesh: MeshSpec = field(default_factory=MeshSpec)
    material: MaterialSpec = field(default_factory=MaterialSpec)
    boundary: BoundarySpec = field(default_factory=BoundarySpec)
    loads: tuple[LoadSpec, ...] = ()
    solve: SolveSpec = field(default_factory=SolveSpec)
    outputs: OutputSpec = field(default_factory=OutputSpec)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "case") -> "CaseSpec":
        data = _mapping(data, ctx)
        _unknown_keys(
            data,
            ("name", "backend", "description", "backend_options", "model", "mesh",
             "material", "boundary", "loads", "solve", "outputs"),
            ctx,
        )
        raw_loads = data.get("loads") or []
        if not isinstance(raw_loads, Sequence) or isinstance(raw_loads, (str, bytes)):
            raise ConfigError(f"{ctx}.loads: expected a list of load definitions")
        loads = tuple(
            LoadSpec.from_mapping(item, f"{ctx}.loads[{i}]") for i, item in enumerate(raw_loads)
        )
        if not loads:
            raise ConfigError(f"{ctx}.loads: at least one load is required")
        return cls(
            name=str(data.get("name") or "case"),
            backend=str(data.get("backend", "builtin")).lower(),
            description=str(data.get("description", "")),
            backend_options=_mapping(data.get("backend_options"), f"{ctx}.backend_options"),
            model=ModelSpec.from_mapping(data.get("model"), f"{ctx}.model"),
            mesh=MeshSpec.from_mapping(data.get("mesh"), f"{ctx}.mesh"),
            material=MaterialSpec.from_mapping(data.get("material"), f"{ctx}.material"),
            boundary=BoundarySpec.from_mapping(data.get("boundary"), f"{ctx}.boundary"),
            loads=loads,
            solve=SolveSpec.from_mapping(data.get("solve"), f"{ctx}.solve"),
            outputs=OutputSpec.from_mapping(data.get("outputs"), f"{ctx}.outputs"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Round-trippable mapping, suitable for writing next to the results."""
        data = asdict(self)
        data["loads"] = list(data["loads"])
        data["boundary"]["fixed_edges"] = list(data["boundary"]["fixed_edges"])
        data["solve"]["apdl"] = list(data["solve"]["apdl"])
        if data["model"]["hole"] is None:
            data["model"].pop("hole")
        return data


# --------------------------------------------------------------------------
# file IO
# --------------------------------------------------------------------------
def load_yaml(path: str | Path) -> dict[str, Any]:
    """Read a YAML file into a plain dict, with a friendly error on failure."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML -> {exc}") from exc
    if raw is None:
        raise ConfigError(f"{path}: file is empty")
    if not isinstance(raw, Mapping):
        raise ConfigError(f"{path}: top level must be a mapping")
    return copy.deepcopy(dict(raw))


def load_case(path: str | Path) -> CaseSpec:
    """Load and validate a single-case YAML file."""
    return CaseSpec.from_mapping(load_yaml(path), ctx=str(path))


def dump_case(case: CaseSpec, path: str | Path) -> Path:
    """Write the resolved case back out as YAML (code-as-documentation)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(case.to_dict(), sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return path
