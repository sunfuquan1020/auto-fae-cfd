"""Case configuration parsing and validation."""

from __future__ import annotations

import pytest
import yaml

from auto_fae.config import CaseSpec, load_case
from auto_fae.errors import ConfigError

MINIMAL = {
    "name": "demo",
    "model": {"type": "plate", "length": 100.0, "height": 20.0, "thickness": 5.0},
    "loads": [{"type": "force", "edge": "right", "fy": -500.0}],
}


def test_minimal_case_applies_documented_defaults():
    case = CaseSpec.from_mapping(MINIMAL)

    assert case.name == "demo"
    assert case.backend == "builtin"
    assert case.boundary.fixed_edges == ("left",)
    assert case.material.youngs_modulus == pytest.approx(210000.0)
    assert case.outputs.contours is True
    assert case.mesh.resolved_size(reference_length=20.0) == pytest.approx(1.0)


def test_explicit_mesh_size_wins_over_default():
    case = CaseSpec.from_mapping({**MINIMAL, "mesh": {"size": 3.0}})

    assert case.mesh.resolved_size(reference_length=20.0) == pytest.approx(3.0)


def test_multiple_fixed_edges_are_deduplicated_in_order():
    case = CaseSpec.from_mapping(
        {**MINIMAL, "boundary": {"fixed_edges": ["bottom", "left", "bottom"]}}
    )

    assert case.boundary.fixed_edges == ("bottom", "left")


def test_case_round_trips_through_yaml(tmp_path):
    case = CaseSpec.from_mapping({**MINIMAL, "material": {"yield_strength": 235.0}})
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump(case.to_dict()), encoding="utf-8")

    reloaded = load_case(path)

    assert reloaded == case


def test_unknown_field_is_rejected_with_the_field_name():
    with pytest.raises(ConfigError, match="thicknes"):
        CaseSpec.from_mapping({**MINIMAL, "model": {**MINIMAL["model"], "thicknes": 5.0}})


def test_missing_required_geometry_is_rejected():
    with pytest.raises(ConfigError, match="length"):
        CaseSpec.from_mapping({**MINIMAL, "model": {"type": "plate", "height": 20.0,
                                                    "thickness": 5.0}})


def test_negative_thickness_is_rejected():
    model = {**MINIMAL["model"], "thickness": -5.0}
    with pytest.raises(ConfigError, match="must be > 0"):
        CaseSpec.from_mapping({**MINIMAL, "model": model})


def test_hole_outside_the_plate_is_rejected():
    model = {**MINIMAL["model"], "hole": {"diameter": 30.0, "x": 5.0, "y": 10.0}}
    with pytest.raises(ConfigError, match="must lie fully inside"):
        CaseSpec.from_mapping({**MINIMAL, "model": model})


def test_case_without_loads_is_rejected():
    with pytest.raises(ConfigError, match="at least one load"):
        CaseSpec.from_mapping({**MINIMAL, "loads": []})


def test_zero_force_load_is_rejected():
    payload = {**MINIMAL, "loads": [{"type": "force", "edge": "right", "fy": 0.0}]}
    with pytest.raises(ConfigError, match="non-zero"):
        CaseSpec.from_mapping(payload)


def test_unknown_edge_is_rejected():
    payload = {**MINIMAL, "loads": [{"type": "force", "edge": "front", "fy": -1.0}]}
    with pytest.raises(ConfigError, match="expected one of"):
        CaseSpec.from_mapping(payload)


def test_poissons_ratio_out_of_range_is_rejected():
    with pytest.raises(ConfigError, match="poissons_ratio"):
        CaseSpec.from_mapping({**MINIMAL, "material": {"poissons_ratio": 0.5}})


def test_imported_model_requires_a_file():
    with pytest.raises(ConfigError, match="requires 'file'"):
        CaseSpec.from_mapping({**MINIMAL, "model": {"type": "cdb"}})


def test_missing_file_reports_the_path(tmp_path):
    with pytest.raises(ConfigError, match="file not found"):
        load_case(tmp_path / "nope.yaml")
