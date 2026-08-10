"""Parameter-study expansion and dotted-path overrides."""

from __future__ import annotations

import pytest
import yaml

from auto_fae.errors import ConfigError
from auto_fae.study import apply_override, load_study

BASE_CASE = {
    "name": "plate",
    "model": {"type": "plate", "length": 100.0, "height": 20.0, "thickness": 5.0},
    "loads": [{"type": "force", "edge": "right", "fy": -500.0}],
}


def _write(tmp_path, name, payload):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def test_override_sets_a_nested_field_without_touching_the_original():
    updated = apply_override(BASE_CASE, "model.thickness", 9.0)

    assert updated["model"]["thickness"] == 9.0
    assert BASE_CASE["model"]["thickness"] == 5.0


def test_override_indexes_into_a_list():
    updated = apply_override(BASE_CASE, "loads.0.fy", -1234.0)

    assert updated["loads"][0]["fy"] == -1234.0


def test_override_creates_missing_intermediate_mappings():
    updated = apply_override(BASE_CASE, "material.yield_strength", 355.0)

    assert updated["material"] == {"yield_strength": 355.0}


def test_override_with_out_of_range_index_is_rejected():
    with pytest.raises(ConfigError, match="out of range"):
        apply_override(BASE_CASE, "loads.3.fy", -1.0)


def test_plain_case_file_expands_to_a_single_case(tmp_path):
    study = load_study(_write(tmp_path, "case.yaml", BASE_CASE))
    cases = study.expand()

    assert len(cases) == 1
    assert cases[0].spec.name == "plate"
    assert cases[0].parameters == {}


def test_grid_mode_expands_the_full_factorial(tmp_path):
    _write(tmp_path, "base.yaml", BASE_CASE)
    path = _write(tmp_path, "study.yaml", {
        "study": {"name": "sweep", "mode": "grid",
                  "parameters": {"model.thickness": [4, 6], "loads.0.fy": [-100, -200, -300]}},
        "base": "base.yaml",
    })

    cases = load_study(path).expand()

    assert len(cases) == 6
    assert {case.spec.model.thickness for case in cases} == {4.0, 6.0}
    assert len({case.spec.name for case in cases}) == 6
    assert cases[0].parameters == {"model.thickness": 4, "loads.0.fy": -100}


def test_zip_mode_pairs_values_by_position(tmp_path):
    path = _write(tmp_path, "study.yaml", {
        "study": {"mode": "zip",
                  "parameters": {"model.thickness": [4, 6], "model.height": [20, 40]}},
        "case": BASE_CASE,
    })

    cases = load_study(path).expand()

    assert [(case.spec.model.thickness, case.spec.model.height) for case in cases] == [
        (4.0, 20.0), (6.0, 40.0)
    ]


def test_zip_mode_rejects_unequal_value_lists(tmp_path):
    path = _write(tmp_path, "study.yaml", {
        "study": {"mode": "zip",
                  "parameters": {"model.thickness": [4, 6], "model.height": [20]}},
        "case": BASE_CASE,
    })

    with pytest.raises(ConfigError, match="equal-length"):
        load_study(path)


def test_case_names_encode_the_swept_values(tmp_path):
    path = _write(tmp_path, "study.yaml", {
        "study": {"parameters": {"model.thickness": [4.0]}},
        "case": BASE_CASE,
    })

    assert load_study(path).expand()[0].spec.name == "plate__thickness=4"


def test_study_without_a_base_case_is_rejected(tmp_path):
    path = _write(tmp_path, "study.yaml", {"study": {"parameters": {"model.thickness": [4]}}})

    with pytest.raises(ConfigError, match="needs 'case'"):
        load_study(path)


def test_invalid_swept_value_fails_validation_at_expansion(tmp_path):
    path = _write(tmp_path, "study.yaml", {
        "study": {"parameters": {"model.thickness": [4.0, -1.0]}},
        "case": BASE_CASE,
    })

    with pytest.raises(ConfigError, match="must be > 0"):
        load_study(path).expand()
