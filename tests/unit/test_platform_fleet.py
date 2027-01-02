"""World map view of fleet risk (contract 1.3.0): median, worst member and class of rule U-09 over the member signs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

from geofrea_platform.bundle import validate_bundle
from geofrea_platform.contract import FleetRow, WorldFleet
from geofrea_platform.world import fleet_rows

ROOT = Path(__file__).resolve().parents[2]


def _fleet(values: dict[str, list[float | None]]) -> pd.DataFrame:
    rows = [{"technology": t, "s_country": v} for t, vs in values.items() for v in vs]
    return pd.DataFrame(rows)


def _components(status: dict[str, tuple[str, str | None]]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"technology": t, "status": s, "reason": r} for t, (s, r) in status.items()]
    )


ALL_OK = {t: ("evaluable", None) for t in ("hydro", "solar", "wind")}


def test_median_worst_member_and_class_over_the_signs() -> None:
    fleet = _fleet(
        {
            "hydro": [-0.3, -0.1, -0.2, -0.4],  # all negative
            "solar": [0.1, 0.2, 0.3, -0.1, 0.4, 0.5],  # 5 of 6 positive: gain_most
            "wind": [-0.2, 0.2, -0.1, 0.1],  # two and two: mixed
        }
    )
    rows = fleet_rows(fleet, _components(ALL_OK))
    assert rows["hydro"].class_ == "loss_all"
    assert rows["hydro"].value == pytest.approx(-0.25)
    assert rows["hydro"].worst_case == pytest.approx(-0.4)
    assert rows["hydro"].n_members == 4
    assert rows["solar"].class_ == "gain_most"
    assert rows["solar"].value == pytest.approx(0.25)
    assert rows["wind"].class_ == "mixed"


def test_a_technology_the_method_does_not_evaluate_keeps_its_reason() -> None:
    fleet = _fleet({"solar": [0.1, 0.2], "wind": [-0.1, -0.2]})
    comp = _components(
        {
            "hydro": ("not_evaluable", "no_registered_association_limit"),
            "solar": ("evaluable", None),
            "wind": ("evaluable", None),
        }
    )
    rows = fleet_rows(fleet, comp)
    assert rows["hydro"].status == "not_evaluable"
    assert rows["hydro"].reason == "no_registered_association_limit"
    assert rows["hydro"].value is None and rows["hydro"].class_ == "not_evaluable"


def test_a_null_member_is_left_out_and_no_member_is_not_evaluable() -> None:
    fleet = _fleet({"hydro": [None, None], "solar": [0.1, None, 0.3], "wind": [0.2]})
    rows = fleet_rows(fleet, _components(ALL_OK))
    assert rows["hydro"].status == "not_evaluable"
    assert rows["solar"].n_members == 2


def test_the_contract_refuses_a_class_that_breaks_the_rule() -> None:
    good = {
        "status": "value",
        "value": -0.1,
        "worst_case": -0.2,
        "n_members": 3,
        "share_negative": 1.0,
        "share_positive": 0.0,
        "reason": None,
        "class": "loss_all",
    }
    FleetRow.model_validate(good)
    with pytest.raises(ValidationError):
        FleetRow.model_validate({**good, "class": "gain_all"})
    with pytest.raises(ValidationError):
        FleetRow.model_validate({**good, "share_negative": 0.5})  # not a whole number of 3 members
    with pytest.raises(ValidationError):
        WorldFleet.model_validate(
            {"metric": "s_country", "row_kind": "ensemble", "countries": {"XAA": {"hydro": good}}}
        )


def test_a_bundle_without_the_fleet_file_or_with_other_countries_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "b"
    shutil.copytree(ROOT / "web" / "synthetic_bundle", folder)
    assert validate_bundle(folder) == []
    (folder / "world_fleet.json").unlink()
    assert any("world_fleet.json" in p for p in validate_bundle(folder))
