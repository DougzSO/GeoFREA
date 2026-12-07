"""The wind-mask sensitivity variant and the reference-wind flag (METHODOLOGY M-F4-07, OQ-043; owner decision 2026-12-06)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from geofrea.climate_forcing import members as mem
from geofrea.climate_forcing.wind_mask import REASON, masked_variant
from geofrea.technical_potential.aggregates import aggregate_scenario

CONFIG = Path(__file__).resolve().parents[2] / "config" / "experiments.yaml"
RANGE = (0.5, 1.5)


def _forcing() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "cell_id": [1, 2, 3, 4, 5, 6, 7],
            "member": ["m_a", "m_a", "m_a", "m_a", "m_a", "m_nowind", "m_b"],
            # inside, the two bounds (inside), above, below, NaN of a member without wind, above in another member
            "delta_wind": np.array(
                [1.0, 0.5, 1.5, 1.5000001, 0.4999999, np.nan, 1.8], dtype="float32"
            ),
            "dT": 2.0,
        }
    )


@pytest.mark.unit
def test_only_values_strictly_outside_the_interval_are_masked_and_the_bounds_stay():
    variant, rejected = masked_variant(_forcing(), RANGE, {"m_a", "m_b"})
    nan = variant["delta_wind"].isna().to_numpy()
    assert nan.tolist() == [
        False,
        False,
        False,
        True,
        True,
        True,
        True,
    ]  # cell 6: NaN already, by declaration
    assert rejected["cell_id"].tolist() == [4, 5, 7]
    assert rejected["member"].tolist() == ["m_a", "m_a", "m_b"]
    assert rejected["delta_wind"].tolist() == pytest.approx([1.5000001, 0.4999999, 1.8], rel=1e-6)
    assert set(rejected["reason"]) == {REASON}
    assert len(variant) == 7  # the row stays: solar never loses a cell-member


@pytest.mark.unit
def test_a_member_without_a_wind_channel_is_never_masked_and_the_input_is_not_modified():
    forcing = _forcing()
    forcing.loc[5, "delta_wind"] = (
        3.0  # a value (not NaN) in a member declared without a wind channel
    )
    before = forcing.copy()
    variant, rejected = masked_variant(forcing, RANGE, {"m_a", "m_b"})
    assert variant.loc[5, "delta_wind"] == 3.0 and 6 not in rejected["cell_id"].tolist()
    pd.testing.assert_frame_equal(forcing, before)  # the main forcing is never changed in place
    assert (variant["dT"] == before["dT"]).all()  # nothing but delta_wind changes


@pytest.mark.unit
def test_the_reference_wind_flag_is_declared_for_bra_ipsl_ssp585_2071_2100_only():
    ensemble = mem.load_ensemble(CONFIG)
    members = mem.resolve_members(ensemble)
    assert mem.member_flags(ensemble, members, "BRA") == {
        "m_ipsl_cm6a_lr_ssp585_2071_2100": ["LOW_REFERENCE_WIND_BASELINE"]
    }
    assert mem.member_flags(ensemble, members, "PRT") == {}
    assert mem.member_flags(ensemble, members, "IND") == {}
    assert ensemble.wind_factor_diagnostic_range == (
        0.5,
        1.5,
    )  # the range is diagnostic: the flag is not derived from it


@pytest.mark.unit
def test_a_flag_that_matches_no_member_fails_loud():
    ensemble = mem.load_ensemble(CONFIG)
    wrong = mem.MemberFlag(
        "BRA", "ipsl_cm6a_lr", "SSP5-8.5", (2041, 2070), "X"
    )  # no such window in this declaration
    bad = mem.Ensemble(
        gcms=ensemble.gcms,
        ssps=ensemble.ssps,
        windows=((2071, 2100),),
        reference_wind_baseline_flags=(wrong,),
    )
    with pytest.raises(mem.MemberResolutionError, match="matches no member"):
        mem.member_flags(bad, mem.resolve_members(bad), "BRA")


@pytest.mark.unit
def test_aggregates_carry_the_member_flags_and_keep_every_member():
    members = ["m0", "m_ipsl_cm6a_lr_ssp585_2071_2100", "m_gfdl_esm4_ssp585_2071_2100"]
    energy = {m: np.array([10.0, 20.0, 30.0]) for m in members}
    agg = aggregate_scenario(
        "central",
        members,
        np.array([1.0, 1.0, 1.0]),
        np.array([1.0, 1.0, 1.0]),
        energy,
        "m0",
        8766.0,
        {"m_ipsl_cm6a_lr_ssp585_2071_2100": ["LOW_REFERENCE_WIND_BASELINE"]},
    )
    assert agg["member_flags"].tolist() == ["", "LOW_REFERENCE_WIND_BASELINE", ""]
    assert agg["E_TWh"].nunique() == 1  # flagging changes no value and drops no member
    unflagged = aggregate_scenario("central", members, np.ones(3), np.ones(3), energy, "m0", 8766.0)
    assert (unflagged["member_flags"] == "").all()


SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "sensitivity" / "wind_mask_sensitivity.py"
)


def _script():
    import importlib.util

    spec = importlib.util.spec_from_file_location("wind_mask_sensitivity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
def test_the_sensitivity_script_refuses_an_output_inside_the_data_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    with pytest.raises(SystemExit) as stop:
        _script().main(["BRA", "--out", str(tmp_path / "data" / "outputs" / "sens")])
    assert stop.value.code == 2  # argparse error: nothing official is ever written by the script


@pytest.mark.unit
def test_the_sensitivity_script_refuses_a_non_empty_output_and_a_missing_data_directory(
    tmp_path, monkeypatch
):
    module = _script()
    out = tmp_path / "out"
    out.mkdir()
    (out / "x").write_text("x", encoding="utf-8")
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    with pytest.raises(SystemExit) as stop:
        module.main(["BRA", "--out", str(out)])
    assert stop.value.code == 2
    monkeypatch.delenv("GEOFREA_DATA_DIR")
    with pytest.raises(SystemExit) as stop:
        module.main(["BRA", "--out", str(tmp_path / "new")])
    assert stop.value.code == 2
