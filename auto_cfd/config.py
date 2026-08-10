"""CFD case configuration: YAML mapping -> validated, immutable dataclasses.

Mirrors :mod:`auto_fae.config` (same validation style, same round-tripping) but
with the fields a CFD run needs: fluid properties, mesh density, discretisation
scheme and convergence controls.

Units are SI: m, m/s, kg/m^3, Pa·s, Pa.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

from auto_fae.config import load_yaml
from auto_fae.errors import ConfigError
from auto_fae.validation import as_mapping as _mapping
from auto_fae.validation import choice as _choice
from auto_fae.validation import number as _number
from auto_fae.validation import reject_unknown_keys as _unknown_keys

MODEL_TYPES = ("cavity",)
SCHEMES = ("upwind", "central")
BACKENDS = ("builtin", "fluent")


@dataclass(frozen=True)
class ModelSpec:
    """Flow domain. Only the lid-driven cavity is built in (see USAGE)."""

    type: str = "cavity"
    length: float = 1.0
    height: float = 1.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "model") -> "ModelSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("type", "length", "height"), ctx)
        return cls(
            type=_choice(data, "type", ctx, MODEL_TYPES, default="cavity"),
            length=_number(data, "length", ctx, default=1.0, positive=True, required=False),
            height=_number(data, "height", ctx, default=1.0, positive=True, required=False),
        )


@dataclass(frozen=True)
class FluidSpec:
    """Newtonian fluid. Give either ``viscosity`` or ``reynolds``, not both."""

    name: str = "fluid"
    density: float = 1.0
    viscosity: float | None = None
    reynolds: float | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "fluid") -> "FluidSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("name", "density", "viscosity", "reynolds"), ctx)
        viscosity = _number(data, "viscosity", ctx, positive=True, required=False)
        reynolds = _number(data, "reynolds", ctx, positive=True, required=False)
        if viscosity is None and reynolds is None:
            raise ConfigError(f"{ctx}: give either 'viscosity' (Pa·s) or 'reynolds'")
        if viscosity is not None and reynolds is not None:
            raise ConfigError(
                f"{ctx}: 'viscosity' and 'reynolds' are mutually exclusive - "
                "sweep one of them, not both"
            )
        return cls(
            name=str(data.get("name", "fluid")),
            density=_number(data, "density", ctx, default=1.0, positive=True, required=False),
            viscosity=viscosity,
            reynolds=reynolds,
        )

    def resolve(self, velocity: float, length: float) -> tuple[float, float]:
        """Return ``(viscosity, reynolds)``, deriving whichever was not given."""
        if self.viscosity is not None:
            return self.viscosity, self.density * velocity * length / self.viscosity
        return self.density * velocity * length / self.reynolds, self.reynolds


@dataclass(frozen=True)
class BoundarySpec:
    """Cavity walls are no-slip; the lid slides at ``lid_velocity`` (m/s, +x)."""

    lid_velocity: float = 1.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "boundary") -> "BoundarySpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("lid_velocity",), ctx)
        velocity = _number(data, "lid_velocity", ctx, default=1.0, required=False)
        if velocity == 0.0:
            raise ConfigError(f"{ctx}.lid_velocity: must be non-zero (nothing would move)")
        return cls(lid_velocity=velocity)


@dataclass(frozen=True)
class MeshSpec:
    """Uniform staggered grid: ``nx`` x ``ny`` finite volumes."""

    nx: int = 64
    ny: int = 64

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "mesh") -> "MeshSpec":
        data = _mapping(data, ctx)
        _unknown_keys(data, ("nx", "ny"), ctx)
        return cls(nx=_cells(data, "nx", ctx), ny=_cells(data, "ny", ctx))

    @property
    def n_cells(self) -> int:
        return self.nx * self.ny


def _cells(data: Mapping[str, Any], key: str, ctx: str) -> int:
    value = data.get(key, 64)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise ConfigError(f"{ctx}.{key}: expected a whole number of cells, got {value!r}")
    value = int(value)
    if not 4 <= value <= 1024:
        raise ConfigError(f"{ctx}.{key}: must be between 4 and 1024 cells, got {value}")
    return value


@dataclass(frozen=True)
class SolveSpec:
    """SIMPLE controls: discretisation, under-relaxation, convergence."""

    scheme: str = "central"
    relax_uv: float = 0.7
    relax_p: float = 0.3
    max_iterations: int = 3000
    tolerance: float = 1.0e-6

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "solve") -> "SolveSpec":
        data = _mapping(data, ctx)
        _unknown_keys(
            data, ("scheme", "relax_uv", "relax_p", "max_iterations", "tolerance"), ctx
        )
        relax_uv = _number(data, "relax_uv", ctx, default=0.7, positive=True, required=False)
        relax_p = _number(data, "relax_p", ctx, default=0.3, positive=True, required=False)
        for name, value in (("relax_uv", relax_uv), ("relax_p", relax_p)):
            if not 0.0 < value <= 1.0:
                raise ConfigError(f"{ctx}.{name}: must be in (0, 1], got {value}")
        iterations = int(
            _number(data, "max_iterations", ctx, default=3000, positive=True, required=False)
        )
        return cls(
            scheme=_choice(data, "scheme", ctx, SCHEMES, default="central"),
            relax_uv=relax_uv,
            relax_p=relax_p,
            max_iterations=iterations,
            tolerance=_number(data, "tolerance", ctx, default=1e-6, positive=True, required=False),
        )

    @property
    def blending(self) -> float:
        """Deferred-correction blend: 0 = pure upwind, 1 = central differencing."""
        return 1.0 if self.scheme == "central" else 0.0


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
class CfdCaseSpec:
    """One fully specified CFD run."""

    name: str
    backend: str = "builtin"
    description: str = ""
    backend_options: dict[str, Any] = field(default_factory=dict)
    model: ModelSpec = field(default_factory=ModelSpec)
    fluid: FluidSpec = field(default_factory=lambda: FluidSpec(viscosity=0.01))
    boundary: BoundarySpec = field(default_factory=BoundarySpec)
    mesh: MeshSpec = field(default_factory=MeshSpec)
    solve: SolveSpec = field(default_factory=SolveSpec)
    outputs: OutputSpec = field(default_factory=OutputSpec)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any], ctx: str = "case") -> "CfdCaseSpec":
        data = _mapping(data, ctx)
        _unknown_keys(
            data,
            ("name", "backend", "description", "backend_options", "model", "fluid",
             "boundary", "mesh", "solve", "outputs"),
            ctx,
        )
        backend = str(data.get("backend", "builtin")).lower()
        if backend not in BACKENDS:
            raise ConfigError(f"{ctx}.backend: expected one of {list(BACKENDS)}, got {backend!r}")
        return cls(
            name=str(data.get("name") or "case"),
            backend=backend,
            description=str(data.get("description", "")),
            backend_options=_mapping(data.get("backend_options"), f"{ctx}.backend_options"),
            model=ModelSpec.from_mapping(data.get("model"), f"{ctx}.model"),
            fluid=FluidSpec.from_mapping(data.get("fluid"), f"{ctx}.fluid"),
            boundary=BoundarySpec.from_mapping(data.get("boundary"), f"{ctx}.boundary"),
            mesh=MeshSpec.from_mapping(data.get("mesh"), f"{ctx}.mesh"),
            solve=SolveSpec.from_mapping(data.get("solve"), f"{ctx}.solve"),
            outputs=OutputSpec.from_mapping(data.get("outputs"), f"{ctx}.outputs"),
        )

    @property
    def reynolds(self) -> float:
        return self.fluid.resolve(abs(self.boundary.lid_velocity), self.model.length)[1]

    @property
    def viscosity(self) -> float:
        return self.fluid.resolve(abs(self.boundary.lid_velocity), self.model.length)[0]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("viscosity", "reynolds"):
            if data["fluid"][key] is None:
                data["fluid"].pop(key)
        return data


def load_case(path) -> CfdCaseSpec:
    """Load and validate a single CFD case file."""
    return CfdCaseSpec.from_mapping(load_yaml(path), ctx=str(path))
