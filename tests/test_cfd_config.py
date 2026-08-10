"""CFD case configuration parsing and validation."""

from __future__ import annotations

import pytest
import yaml

from auto_cfd.config import CfdCaseSpec, load_case
from auto_fae.errors import ConfigError

MINIMAL = {
    "name": "cavity",
    "fluid": {"density": 1.0, "reynolds": 100.0},
    "mesh": {"nx": 32, "ny": 32},
}


def test_minimal_case_applies_documented_defaults():
    case = CfdCaseSpec.from_mapping(MINIMAL)

    assert case.backend == "builtin"
    assert case.model.type == "cavity"
    assert case.boundary.lid_velocity == pytest.approx(1.0)
    assert case.solve.scheme == "central"
    assert case.solve.blending == pytest.approx(1.0)


def test_reynolds_number_derives_the_viscosity():
    case = CfdCaseSpec.from_mapping(MINIMAL)

    assert case.reynolds == pytest.approx(100.0)
    assert case.viscosity == pytest.approx(0.01)      # mu = rho*U*L/Re


def test_viscosity_derives_the_reynolds_number():
    payload = {**MINIMAL, "fluid": {"density": 1.2, "viscosity": 0.02},
               "boundary": {"lid_velocity": 2.0}, "model": {"length": 0.5}}

    case = CfdCaseSpec.from_mapping(payload)

    assert case.reynolds == pytest.approx(1.2 * 2.0 * 0.5 / 0.02)


def test_giving_both_viscosity_and_reynolds_is_rejected():
    payload = {**MINIMAL, "fluid": {"density": 1.0, "viscosity": 0.01, "reynolds": 100.0}}

    with pytest.raises(ConfigError, match="mutually exclusive"):
        CfdCaseSpec.from_mapping(payload)


def test_giving_neither_viscosity_nor_reynolds_is_rejected():
    with pytest.raises(ConfigError, match="viscosity"):
        CfdCaseSpec.from_mapping({**MINIMAL, "fluid": {"density": 1.0}})


def test_upwind_scheme_disables_the_central_blending():
    case = CfdCaseSpec.from_mapping({**MINIMAL, "solve": {"scheme": "upwind"}})

    assert case.solve.blending == pytest.approx(0.0)


def test_unknown_scheme_is_rejected():
    with pytest.raises(ConfigError, match="expected one of"):
        CfdCaseSpec.from_mapping({**MINIMAL, "solve": {"scheme": "quick"}})


def test_relaxation_outside_the_valid_range_is_rejected():
    with pytest.raises(ConfigError, match="must be in"):
        CfdCaseSpec.from_mapping({**MINIMAL, "solve": {"relax_p": 1.5}})


def test_fractional_cell_count_is_rejected():
    with pytest.raises(ConfigError, match="whole number of cells"):
        CfdCaseSpec.from_mapping({**MINIMAL, "mesh": {"nx": 32.5, "ny": 32}})


def test_absurd_cell_count_is_rejected_before_it_allocates():
    with pytest.raises(ConfigError, match="between 4 and 1024"):
        CfdCaseSpec.from_mapping({**MINIMAL, "mesh": {"nx": 4096, "ny": 4096}})


def test_unknown_field_is_rejected_with_the_field_name():
    with pytest.raises(ConfigError, match="viscocity"):
        CfdCaseSpec.from_mapping({**MINIMAL, "fluid": {"viscocity": 0.01}})


def test_unknown_backend_is_rejected():
    with pytest.raises(ConfigError, match="expected one of"):
        CfdCaseSpec.from_mapping({**MINIMAL, "backend": "openfoam"})


def test_case_round_trips_through_yaml(tmp_path):
    case = CfdCaseSpec.from_mapping(MINIMAL)
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case.to_dict()), encoding="utf-8")

    assert load_case(path) == case
