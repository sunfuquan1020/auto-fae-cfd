"""MAPDL backend logic, exercised against a recording stand-in for PyMAPDL.

No Ansys license is involved: the fake records the APDL calls the backend makes,
so the command sequence, load splitting and metric extraction stay covered.
Talking to a real solver still has to be verified on a licensed machine.
"""

from __future__ import annotations

import numpy as np
import pytest

from auto_fae.backends.mapdl import MapdlBackend
from auto_fae.config import CaseSpec
from auto_fae.errors import SolveError

CASE = {
    "name": "mapdl_plate",
    "backend": "mapdl",
    "model": {"type": "plate", "length": 200.0, "height": 60.0, "thickness": 8.0},
    "mesh": {"size": 4.0},
    "material": {"youngs_modulus": 210000.0, "poissons_ratio": 0.3,
                 "density": 7850.0, "yield_strength": 235.0},
    "boundary": {"fixed_edge": "left"},
    "loads": [{"type": "force", "edge": "right", "fy": -2000.0}],
    "outputs": {"contours": False},
}

NODE_COUNT = 10


class FakePostProcessing:
    def nodal_eqv_stress(self):
        return np.array([10.0, 47.0, 23.5])

    def nodal_displacement(self):
        return np.array([[0.0, 0.0, 0.0], [0.1, -0.4, 0.0], [0.05, -0.2, 0.0]])


class FakeMesh:
    nodes = np.array([[0.0, 0.0], [200.0, 0.0], [200.0, 60.0], [0.0, 60.0]])
    n_node = 4
    n_elem = 1


class FakeMapdl:
    """Records every APDL call so tests can assert on the command sequence."""

    def __init__(self):
        self.calls: list[tuple[str, tuple, dict]] = []
        self.parameters: dict[str, float] = {}
        self.mesh = FakeMesh()
        self.post_processing = FakePostProcessing()

    def __getattr__(self, name):
        def recorder(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return ""

        return recorder

    def get_value(self, entity, entnum, item1, it1num=None, *args, **kwargs):
        self.calls.append(("get_value", (entity, entnum, item1, it1num), {}))
        if str(entity).upper() == "NODE" and str(item1).upper() == "COUNT":
            return NODE_COUNT
        if str(entity).upper() == "SSUM":
            return 200.0 * 60.0 * 8.0
        if str(entity).upper() == "FSUM":
            return 2000.0 if str(it1num).upper() == "FY" else 0.0
        return 0.0

    def names(self) -> list[str]:
        return [call[0] for call in self.calls]

    def find(self, name: str) -> list[tuple]:
        return [call[1] for call in self.calls if call[0] == name]


@pytest.fixture
def backend():
    instance = MapdlBackend()
    instance._mapdl = FakeMapdl()
    return instance


def _solve(backend, tmp_path, overrides=None):
    payload = {**CASE, **(overrides or {})}
    return backend.solve(CaseSpec.from_mapping(payload), tmp_path)


def test_plate_model_is_built_meshed_solved_and_post_processed(backend, tmp_path):
    result = _solve(backend, tmp_path)
    names = backend._mapdl.names()

    assert result.ok
    assert names.index("prep7") < names.index("amesh") < names.index("solve")
    assert names.index("solve") < names.index("post1")
    assert backend._mapdl.find("rectng") == [(0.0, 200.0, 0.0, 60.0)]
    assert backend._mapdl.find("esize") == [(4.0,)]


def test_material_properties_reach_mp_commands(backend, tmp_path):
    _solve(backend, tmp_path)

    properties = {args[0]: args[2] for args in backend._mapdl.find("mp")}
    assert properties["EX"] == pytest.approx(210000.0)
    assert properties["PRXY"] == pytest.approx(0.3)
    assert properties["DENS"] == pytest.approx(7850.0e-12)   # kg/m^3 -> tonne/mm^3


def test_hole_is_subtracted_from_the_plate(backend, tmp_path):
    overrides = {"model": {**CASE["model"], "hole": {"diameter": 24.0, "x": 70.0, "y": 30.0}}}

    _solve(backend, tmp_path, overrides)

    assert backend._mapdl.find("cyl4") == [(70.0, 30.0, 12.0)]
    assert backend._mapdl.find("asba") == [(1, 2)]


def test_force_is_split_across_the_selected_edge_nodes(backend, tmp_path):
    _solve(backend, tmp_path)

    assert backend._mapdl.find("f") == [("ALL", "FY", -2000.0 / NODE_COUNT)]

    selections = backend._mapdl.find("nsel")
    assert any(args[2] == "X" and args[3] <= 200.0 <= args[4] for args in selections), \
        "loaded edge must be selected by its X location"


def test_fixed_edge_becomes_a_full_constraint(backend, tmp_path):
    _solve(backend, tmp_path)

    assert ("ALL", "ALL", 0.0) in backend._mapdl.find("d")


def test_pressure_load_uses_the_sf_command(backend, tmp_path):
    overrides = {"loads": [{"type": "pressure", "edge": "top", "value": 0.5}]}

    _solve(backend, tmp_path, overrides)

    assert backend._mapdl.find("sf") == [("ALL", "PRES", 0.5)]


def test_extra_apdl_commands_run_before_solve(backend, tmp_path):
    _solve(backend, tmp_path, {"solve": {"apdl": ["NSUBST,1"]}})

    names = backend._mapdl.names()
    assert ("NSUBST,1",) in backend._mapdl.find("run")
    assert names.index("run") < names.index("solve")


def test_metrics_are_extracted_from_the_result_file(backend, tmp_path):
    result = _solve(backend, tmp_path)

    assert result.metrics["max_von_mises_mpa"] == pytest.approx(47.0)
    assert result.metrics["safety_factor"] == pytest.approx(235.0 / 47.0)
    assert result.metrics["max_disp_y_mm"] == pytest.approx(-0.4)
    assert result.metrics["max_displacement_mm"] == pytest.approx((0.1 ** 2 + 0.4 ** 2) ** 0.5)
    assert result.metrics["mass_kg"] == pytest.approx(200.0 * 60.0 * 8.0 * 1e-9 * 7850.0)


def test_macro_model_skips_the_declarative_boundary_and_loads(backend, tmp_path):
    macro = tmp_path / "build.mac"
    macro.write_text("/PREP7\n", encoding="utf-8")
    overrides = {"model": {"type": "macro", "file": str(macro), "parameters": {"thk": 8.0}}}

    _solve(backend, tmp_path, overrides)

    assert backend._mapdl.find("input") == [(str(macro.resolve()),)]
    assert backend._mapdl.find("f") == []
    assert backend._mapdl.find("d") == []
    assert backend._mapdl.parameters == {"THK": 8.0}


def test_missing_model_file_is_reported_clearly(backend, tmp_path):
    overrides = {"model": {"type": "cdb", "file": str(tmp_path / "absent.cdb")}}

    with pytest.raises(SolveError, match="model file not found"):
        _solve(backend, tmp_path, overrides)
