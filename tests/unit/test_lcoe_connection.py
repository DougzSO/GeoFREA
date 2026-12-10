"""Group 3 inputs of F6 (COMMAND 83): conversion to 2024 USD, the refusal of a run with unsourced costs, the degradation bounds of a cell."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from geofrea.core.config_loader import load_parameters, load_technologies
from geofrea.core.schemas import UnitCost
from geofrea.lcoe_modeling.connection import (
    ConversionError,
    DegradationModel,
    group3_problems,
    load_conversion_indices,
    resolve_group3,
    to_usd_2024,
    transmission_efficiency_report,
)
from geofrea.lcoe_modeling.inputs import LcoeMissingInputError, resolve_technology_costs

REPO = Path(__file__).resolve().parents[2]


def _real_data_dir() -> Path | None:
    """The real data directory, read from the key `GEOFREA_DATA_DIR` of `.env` (the autouse fixture of conftest points the variable at a temporary directory)."""
    env = REPO / ".env"
    values = dict(
        line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines() if line.startswith("GEOFREA_DATA_DIR=")
    ) if env.is_file() else {}
    value = values.get("GEOFREA_DATA_DIR", "").strip().strip('"')
    return Path(value) if value else None


_skip_without_real_data = pytest.mark.skipif(
    _real_data_dir() is None,
    reason="GEOFREA_DATA_DIR is not set in .env: the test reads files of the real data directory (fleet file, World Bank indices), which CI does not have",
)
PARAMETERS = REPO / "config" / "parameters.json"
TECHNOLOGIES = REPO / "config" / "technologies.yaml"


def _indices_file(tmp_path, deflator=None, fx=None):
    """Synthetic World Bank series for the country XXX: the deflator doubles from 2020 to 2024 and one US dollar buys 4 units in 2024."""
    data = {
        "source": "synthetic",
        "accessed": "2026-01-01",
        "indicators": {
            "NY.GDP.DEFL.ZS": {"values": {"XXX": deflator or {"2020": 50.0, "2024": 100.0}}},
            "PA.NUS.FCRF": {"values": {"XXX": fx or {"2024": 4.0}}},
        },
    }
    path = tmp_path / "indices.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _cost(**kw):
    base = {
        "value": 2.0,
        "low": 1.0,
        "high": 3.0,
        "unit": "MXXX/km",
        "currency": "XXX",
        "scale": 1.0e6,
        "per": "km",
        "price_year": 2020,
        "status": "sourced",
    }
    base.update(kw)
    return UnitCost.model_validate(base)


@pytest.mark.unit
def test_conversion_to_2024_usd_follows_the_deflator_and_the_exchange_rate(tmp_path):
    indices = load_conversion_indices(_indices_file(tmp_path), "XXX")
    # 2 million XXX of 2020 = 4 million of 2024 (deflator 50 -> 100) = 1 million USD (4 XXX per USD)
    assert to_usd_2024(2.0, _cost(), indices) == pytest.approx(1.0e6)
    assert indices.factor(2024) == pytest.approx(0.25)


@pytest.mark.unit
def test_a_usd_cost_of_2024_needs_no_index_and_a_missing_index_is_named(tmp_path):
    usd = _cost(currency="USD", scale=1.0, price_year=2024)
    assert to_usd_2024(5.0, usd, None) == 5.0
    with pytest.raises(ConversionError, match="no conversion indices"):
        to_usd_2024(5.0, _cost(), None)
    no_year = load_conversion_indices(_indices_file(tmp_path, deflator={"2024": 100.0}), "XXX")
    with pytest.raises(ConversionError, match="NY.GDP.DEFL.ZS 2020"):
        to_usd_2024(5.0, _cost(), no_year)
    no_fx = load_conversion_indices(_indices_file(tmp_path, fx={"2023": 4.0}), "XXX")
    with pytest.raises(ConversionError, match="PA.NUS.FCRF 2024"):
        to_usd_2024(5.0, _cost(), no_fx)


@pytest.mark.unit
def test_a_missing_index_file_or_country_is_an_error_not_a_default(tmp_path):
    with pytest.raises(ConversionError, match="not found"):
        load_conversion_indices(tmp_path / "absent.json", "XXX")
    with pytest.raises(ConversionError, match="YYY"):
        load_conversion_indices(_indices_file(tmp_path), "YYY")


@pytest.mark.unit
def test_a_null_price_year_is_refused_with_the_source_to_confirm():
    with pytest.raises(ConversionError, match="price_year is null"):
        to_usd_2024(1.0, _cost(price_year=None, status="verify", source="acer2023uic"), None)


@pytest.mark.unit
def test_a_cost_to_be_sourced_has_no_number_and_a_sourced_one_has_its_range():
    UnitCost.model_validate(
        {"unit": "BRL/km", "currency": "BRL", "per": "km", "status": "to_be_sourced"}
    )
    with pytest.raises(ValueError, match="to_be_sourced"):
        _cost(status="to_be_sourced")  # a value with the status that says there is none
    with pytest.raises(ValueError, match="needs value, low and high"):
        _cost(low=None)
    with pytest.raises(ValueError, match="within"):
        _cost(value=5.0)


@pytest.fixture(scope="module")
def parameters():
    return load_parameters(PARAMETERS)


@pytest.fixture(scope="module")
def registry():
    return load_technologies(TECHNOLOGIES)


@pytest.mark.unit
def test_f6_is_refused_while_a_group_3_cost_is_to_be_sourced_and_the_message_cites_oq_001(parameters, registry):
    bra = parameters.countries["BRA"]
    open_cost = UnitCost.model_validate(
        {"unit": "BRL/km", "currency": "BRL", "per": "km", "status": "to_be_sourced", "open_question": "OQ-001"}
    )
    connection = bra.connection.model_copy(update={"line_cost_per_km": open_cost})
    with pytest.raises(LcoeMissingInputError) as caught:
        resolve_technology_costs("BRA", "wind", registry.technologies["wind"], bra.technologies.wind, connection)
    text = str(caught.value)
    assert "line_cost_per_km (no value, status to_be_sourced; OQ-001)" in text
    assert "bay_cost" not in text and "road_cost_per_km" not in text  # recorded, or excluded from the central scenario
    assert "capex_usd_per_kw" not in text  # what is recorded is not listed


@pytest.mark.unit
def test_a_country_without_the_connection_block_is_refused(parameters, registry):
    ind = parameters.countries["IND"]
    with pytest.raises(LcoeMissingInputError, match="no `connection` block"):
        resolve_technology_costs("IND", "wind", registry.technologies["wind"], ind.technologies.wind, None)


@pytest.mark.unit
def test_the_validator_accepts_the_three_real_countries_for_both_technologies(parameters):
    """COMMAND 86: every cost has a value and a price year (the IND bay is a proxy, the road is excluded), so F6 is accepted without running."""
    for iso in ("BRA", "IND", "PRT"):
        country = parameters.countries[iso]
        for tech in ("solar", "wind"):
            assert group3_problems(iso, tech, country.connection, getattr(country.technologies, tech)) == [], (iso, tech)


@pytest.mark.unit
def test_the_central_scenario_without_road_bills_nothing_and_keeps_the_sensitivity_value(parameters):
    prt = parameters.countries["PRT"]
    assert prt.connection.road_cost_excluded
    g3 = resolve_group3("PRT", "solar", prt.connection, prt.technologies.solar, _indices_for_prt(prt))
    assert g3.road_cost_excluded and g3.nominal["road_cost_usd_per_km"] == 0.0
    assert g3.ranges["road_cost_usd_per_km"][:2] == (0.0, 0.0)  # a fixed zero, not a sampled cost
    assert g3.road_high_usd_per_km == pytest.approx(631096.0)  # road_cost_high of PRT: the DNIT 2016 cost in 2024 USD (USD price year 2024, no conversion)
    # a country with a sourced road cost is billed: the flag off makes the cost a required item again
    billed = prt.connection.model_copy(update={"road_cost_excluded": False})
    assert any(p.startswith("road_cost_per_km (no value") for p in group3_problems("PRT", "solar", billed, prt.technologies.solar))


def _indices_for_prt(prt):
    from geofrea.lcoe_modeling.connection import ConversionIndices

    return ConversionIndices("PRT", {2023: 100.0, 2024: 100.0}, {2024: 1.0}, "synthetic", "2026-01-01")


@pytest.mark.unit
def test_the_synthetic_country_resolves_and_its_group_3_values_reach_the_kernel_keys(parameters, registry):
    zzz = parameters.countries["ZZZ"]
    for tech in ("solar", "wind"):
        resolved = resolve_technology_costs(
            "ZZZ", tech, registry.technologies[tech], getattr(zzz.technologies, tech), zzz.connection
        )
        g3 = resolved.group3
        assert resolved.nominal["line_cost_usd_per_km"] == 100000.0  # USD 2024: no conversion
        assert resolved.nominal["reference_project_mw"] == 100.0
        assert resolved.nominal["transmission_loss_per_km"] == 0.0
        assert g3.long_distance_flag_km == 100.0
        names = [s.name for s in resolved.ranges]
        assert {"degradation_weight", "line_cost_usd_per_km", "bay_cost_usd", "tortuosity_grid"} <= set(names)
        # the degradation weight is a position between the bounds, uniform on [0, 1]
        spec = next(s for s in resolved.ranges if s.name == "degradation_weight")
        assert (spec.low, spec.high, spec.distribution) == (0.0, 1.0, "uniform")


@pytest.mark.unit
def test_wind_nominal_weight_places_the_value_inside_its_range_and_pv_nominal_is_the_median(parameters):
    zzz = parameters.countries["ZZZ"]
    wind = resolve_group3("ZZZ", "wind", zzz.connection, zzz.technologies.wind, None)
    entry = zzz.technologies.wind.degradation_rate
    low, high = wind.degradation.single
    assert (low, high) == (entry.range.min, entry.range.max)
    assert low + wind.nominal["degradation_weight"] * (high - low) == pytest.approx(entry.value)
    solar = resolve_group3("ZZZ", "solar", zzz.connection, zzz.technologies.solar, None)
    assert solar.nominal["degradation_weight"] == 0.0  # the central PV rate is the median of the zone
    zones = zzz.technologies.solar.degradation_by_zone.zones
    assert solar.degradation.by_zone[3][0] == zones["T3"].median
    assert solar.degradation.by_zone[3][1] == zones["T3"].mean


@pytest.mark.unit
def test_degradation_bounds_per_cell_cap_hot_zones_at_t7_and_flag_cells_without_a_zone():
    by_zone = {z: (0.004 + 0.001 * z, 0.005 + 0.001 * z) for z in range(1, 8)}
    model = DegradationModel(single=None, by_zone=by_zone)
    zone = np.array([1, 7, 8, 9, 10, 0], dtype="int8")
    low, high, known = model.bounds_for_cells(zone, len(zone))
    assert known.tolist() == [True, True, True, True, True, False]
    np.testing.assert_allclose(low[:5], [0.005, 0.011, 0.011, 0.011, 0.011])  # T8 to T10 take T7
    np.testing.assert_allclose(high[:5], [0.006, 0.012, 0.012, 0.012, 0.012])
    with pytest.raises(ConversionError, match="pvcz_zone"):
        model.bounds_for_cells(None, 3)
    single = DegradationModel(single=(0.0017, 0.0053), by_zone=None)
    low, high, known = single.bounds_for_cells(None, 4)
    assert known.all() and (low == 0.0017).all() and (high == 0.0053).all()


@pytest.mark.unit
def test_hot_zone_sensitivity_replaces_the_bounds_of_t7_and_above_only(parameters):
    by_zone = {z: (0.004 + 0.001 * z, 0.005 + 0.001 * z) for z in range(1, 8)}
    hot = DegradationModel(single=None, by_zone=by_zone).with_hot_zone_rate(0.0094, 7)
    assert hot.by_zone[7] == (0.0094, 0.0094)
    assert all(hot.by_zone[z] == by_zone[z] for z in range(1, 7))
    with pytest.raises(ConversionError, match="by zone"):
        DegradationModel(single=(0.001, 0.002), by_zone=None).with_hot_zone_rate(0.0094, 7)
    # the real countries carry the rate of Straub and Mueck 2025 for PV and none for wind
    for iso in ("BRA", "IND", "PRT"):
        tech = parameters.countries[iso].technologies
        hz = tech.solar.degradation_by_zone.hot_zone_sensitivity
        assert (hz.rate, hz.applies_from_zone) == (0.0094, 7)
        assert not hasattr(tech.wind, "degradation_by_zone")
    zzz = parameters.countries["ZZZ"]
    assert resolve_group3("ZZZ", "solar", zzz.connection, zzz.technologies.solar, None).hot_zone_sensitivity is None


@pytest.mark.unit
def test_the_efficiency_report_floors_at_zero_and_counts_cells_below_ninety_percent():
    d = np.array([0.0, 50.0, 400.0, 5000.0])  # km
    eta_min, below = transmission_efficiency_report(d, 1.25, 0.0005)
    assert eta_min == 0.0  # the last cell is floored
    assert below == 2  # 1 - 0.0005*1.25*400 = 0.75 and the floored one; 50 km gives 0.96875
    assert transmission_efficiency_report(d, 1.25, 0.0) == (1.0, 0)


@pytest.mark.unit
@pytest.mark.requires_data
@_skip_without_real_data
def test_the_fleet_file_of_the_degradation_zones_is_present_and_the_conversion_indices_are_loadable():
    """The fleet file and the World Bank indices live in GEOFREA_DATA_DIR/external: a missing file fails this test (pending for Douglas)."""
    # the autouse fixture of conftest points GEOFREA_DATA_DIR at a temporary directory: the real one is read from the key of `.env` (only that key)
    root_dir = _real_data_dir()
    assert root_dir is not None
    root = root_dir
    fleet = root / "external" / "pv_degradation" / "Fleet_results_public_2022_02_02.csv"
    assert fleet.is_file(), f"fleet data absent: {fleet}"
    indices = root / "external" / "world_bank" / "conversion_indices.json"
    for iso in ("BRA", "IND", "PRT"):
        loaded = load_conversion_indices(indices, iso)
        assert loaded.factor(2024) > 0


@pytest.mark.unit
def test_an_excluded_road_resolves_for_f6_with_a_fixed_zero_in_the_design(parameters, registry):
    zzz = parameters.countries["ZZZ"]
    connection = zzz.connection.model_copy(update={"road_cost_excluded": True})
    resolved = resolve_technology_costs(
        "ZZZ", "wind", registry.technologies["wind"], zzz.technologies.wind, connection
    )
    assert resolved.nominal["road_cost_usd_per_km"] == 0.0
    spec = next(s for s in resolved.ranges if s.name == "road_cost_usd_per_km")
    assert (spec.low, spec.nominal, spec.high) == (0.0, 0.0, 0.0)
    assert resolved.group3.road_cost_excluded


@pytest.mark.unit
@pytest.mark.requires_data
@_skip_without_real_data
def test_the_real_countries_resolve_to_2024_usd_with_the_world_bank_indices_of_the_data_dir(parameters):
    """The costs of the three countries convert with the indices written by `scripts/data/fetch_conversion_indices.py` (read from the key of `.env`)."""
    root_dir = _real_data_dir()
    assert root_dir is not None
    indices_file = root_dir / "external" / "world_bank" / "conversion_indices.json"
    for iso in ("BRA", "IND", "PRT"):
        country = parameters.countries[iso]
        indices = load_conversion_indices(indices_file, iso)
        for tech in ("solar", "wind"):
            g3 = resolve_group3(iso, tech, country.connection, getattr(country.technologies, tech), indices)
            assert g3.road_cost_excluded and g3.nominal["road_cost_usd_per_km"] == 0.0
            assert 5e4 < g3.nominal["line_cost_usd_per_km"] < 1e6  # BRA 111 thousand, IND 130 thousand, PRT 411 thousand USD/km
            assert 1e5 < g3.nominal["bay_cost_usd"] < 5e6
            assert g3.road_high_usd_per_km is not None and g3.road_high_usd_per_km > 5e5  # the sensitivity road_cost_high


@pytest.mark.unit
def test_a_reporting_range_on_an_uncertain_parameter_is_listed_as_missing_and_never_sampled(parameters, registry):
    """DEC-081 item c: the run is refused with a listed input, not with a `SamplingError` when the specs are built."""
    bra = parameters.countries["BRA"]
    capex = bra.technologies.wind.capex_usd_per_kw
    reporting = capex.range.model_copy(update={"distribution": "reporting"})
    wind = bra.technologies.wind.model_copy(update={"capex_usd_per_kw": capex.model_copy(update={"range": reporting})})
    with pytest.raises(LcoeMissingInputError, match="capex_usd_per_kw range .*reporting"):
        resolve_technology_costs("BRA", "wind", registry.technologies["wind"], wind, bra.connection)


# --- the US deflator: a USD cost of a price year other than 2024 (COMMAND 158, DEC-071) ---------------------------------

US_2024, US_2025 = 119.027387038617, 122.361624831936  # World Bank NY.GDP.DEFL.ZS, USA, collected 2026-11-15 (DEC-071)


def _indices_file_with_us(tmp_path, us=None, manual=None):
    """The synthetic series of XXX plus the United States (and, when given, the entry recorded by hand)."""
    data = json.loads(_indices_file(tmp_path).read_text(encoding="utf-8"))
    data["indicators"]["NY.GDP.DEFL.ZS"]["values"]["USA"] = us if us is not None else {"2023": 116.144257693854, "2024": US_2024, "2025": US_2025}
    if manual is not None:
        data["indicators"]["NY.GDP.DEFL.ZS"]["manual"] = {"USA": manual}
    path = tmp_path / "indices_us.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.unit
def test_a_usd_cost_of_2025_is_converted_with_the_us_deflator(tmp_path):
    indices = load_conversion_indices(_indices_file_with_us(tmp_path), "XXX")
    usd_2025 = _cost(currency="USD", scale=1.0, price_year=2025)
    converted = to_usd_2024(37.0, usd_2025, indices)
    assert converted == pytest.approx(37 * US_2024 / US_2025, abs=0.01)
    assert converted == pytest.approx(35.99, abs=0.01)
    assert indices.usd_factor(2025) == pytest.approx(0.97275, abs=1e-5)
    # the scale of the unit applies as for any currency; a 2024 value still needs no index and an older year uses the same series
    assert to_usd_2024(2.0, _cost(currency="USD", scale=1.0e6, price_year=2025), indices) == pytest.approx(2.0e6 * US_2024 / US_2025)
    assert to_usd_2024(5.0, _cost(currency="USD", scale=1.0, price_year=2024), None) == 5.0
    assert to_usd_2024(10.0, _cost(currency="USD", scale=1.0, price_year=2023), indices) == pytest.approx(10 * US_2024 / 116.144257693854)


@pytest.mark.unit
def test_a_usd_cost_whose_year_has_no_us_index_is_refused_and_so_is_a_file_without_the_series(tmp_path):
    indices = load_conversion_indices(_indices_file_with_us(tmp_path), "XXX")
    with pytest.raises(ConversionError, match="NY.GDP.DEFL.ZS USA 2022"):
        to_usd_2024(1.0, _cost(currency="USD", scale=1.0, price_year=2022), indices)
    without_us = load_conversion_indices(_indices_file(tmp_path), "XXX")
    assert without_us.us_deflator == {}
    with pytest.raises(ConversionError, match="needs a US deflator, which is not loaded"):
        to_usd_2024(1.0, _cost(currency="USD", scale=1.0, price_year=2025), without_us)
    with pytest.raises(ConversionError, match="no conversion indices"):
        to_usd_2024(1.0, _cost(currency="USD", scale=1.0, price_year=2025), None)


@pytest.mark.unit
def test_the_conversions_of_other_currencies_do_not_depend_on_the_us_series(tmp_path):
    with_us = load_conversion_indices(_indices_file_with_us(tmp_path), "XXX")
    without = load_conversion_indices(_indices_file(tmp_path), "XXX")
    for indices in (with_us, without):
        assert to_usd_2024(2.0, _cost(), indices) == pytest.approx(1.0e6)
        assert indices.factor(2024) == pytest.approx(0.25)


@pytest.mark.unit
def test_a_manual_us_value_fills_a_year_the_api_lacks_and_never_replaces_an_api_value(tmp_path):
    manual = {
        "values": {"2024": 100.0, "2025": US_2025},
        "source": "World Bank NY.GDP.DEFL.ZS, USA, read by the author",
        "collected": "2026-11-16",
        "note": "2025 may be provisional",
    }
    api_without_2025 = {"2023": 116.144257693854, "2024": US_2024}
    indices = load_conversion_indices(_indices_file_with_us(tmp_path, us=api_without_2025, manual=manual), "XXX")
    assert indices.us_deflator[2025] == US_2025  # the manual value fills the gap
    assert indices.us_deflator[2024] == US_2024  # the API value stays
    assert to_usd_2024(37.0, _cost(currency="USD", scale=1.0, price_year=2025), indices) == pytest.approx(37 * US_2024 / US_2025)


@pytest.mark.unit
def test_d_f6_008_still_refuses_a_cost_parameter_in_usd_of_a_year_other_than_2024(parameters, registry):
    """The US deflator converts the connection costs (`UnitCost`); a `VerifiedValue` cost whose `price_year` is not 2024 is still listed as missing."""
    bra = parameters.countries["BRA"]
    capex = bra.technologies.wind.capex_usd_per_kw
    wind = bra.technologies.wind.model_copy(update={"capex_usd_per_kw": capex.model_copy(update={"price_year": 2025})})
    with pytest.raises(LcoeMissingInputError, match=r"capex_usd_per_kw price_year \(is 2025, S-07 needs 2024\)"):
        resolve_technology_costs("BRA", "wind", registry.technologies["wind"], wind, bra.connection)
