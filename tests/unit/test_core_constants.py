"""One definition each (I-4 of the pre-research audit): the shared values of `core/constants.py` are read by the modules and agree with the configuration."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from geofrea.climate_forcing import hazards, members
from geofrea.core import constants
from geofrea.data_acquisition.fetchers import cmip6, era5, wind
from geofrea.land_eligibility import pipeline as land_pipeline
from geofrea.siting_layers import physical_layers

EXPERIMENTS = Path(__file__).resolve().parents[2] / "config" / "experiments.yaml"


@pytest.mark.unit
def test_the_reference_period_of_the_configuration_is_the_one_the_modules_read():
    windows = yaml.safe_load(EXPERIMENTS.read_text(encoding="utf-8"))["windows"]
    assert (
        windows["reference"]["start_year"],
        windows["reference"]["end_year"],
    ) == constants.REFERENCE_PERIOD
    assert not hasattr(era5, "REFERENCE_PERIOD")  # read from constants
    assert cmip6.YEAR_RANGES["historical"] is constants.REFERENCE_PERIOD
    assert not hasattr(members, "REFERENCE_WINDOW") and not hasattr(hazards, "REFERENCE_YEARS")


@pytest.mark.unit
def test_f6_summarises_no_quantile_and_no_phase_reads_the_retired_constant():
    """`LCOE_QUANTILES` stays in `constants` only to keep the code fingerprint of F1 to F5; nothing may read it (M-F6-13)."""
    src = Path(__file__).resolve().parents[2] / "src"
    hits = [
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if p.name != "constants.py" and "LCOE_QUANTILES" in p.read_text(encoding="utf-8")
    ]
    assert hits == []


@pytest.mark.unit
def test_the_wind_atlas_heights_have_one_definition():
    assert land_pipeline.WIND_HEIGHTS_M is constants.WIND_HEIGHTS_M
    assert physical_layers.WIND_HEIGHTS_M is constants.WIND_HEIGHTS_M
    assert wind.GWA_HEIGHTS_M is constants.WIND_HEIGHTS_M
