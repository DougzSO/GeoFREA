"""Cache and fingerprint isolation of `hydrology_forcing` (a sibling of the solar and wind chain, METHODOLOGY M-F4-03)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import geofrea
from geofrea.core.code_fingerprint import PHASE_CODE_ROOTS, code_fingerprint, phase_modules
from geofrea.core.config_fingerprint import PHASE_CONFIG_SCOPE

pytestmark = pytest.mark.unit

SRC = Path(geofrea.__file__).resolve().parent
PHASE = "hydrology_forcing"


@pytest.fixture
def source_copy(tmp_path) -> Path:
    target = tmp_path / "geofrea"
    shutil.copytree(SRC, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def _all(root: Path) -> dict[str, str]:
    return {p: code_fingerprint(p, root) for p in PHASE_CODE_ROOTS}


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_phase_is_registered_in_both_scopes_and_reads_no_config_file():
    assert PHASE in PHASE_CONFIG_SCOPE and PHASE in PHASE_CODE_ROOTS
    assert not any(
        PHASE_CONFIG_SCOPE[PHASE].values()
    )  # constants live in the module: a change is a code change


def test_the_closure_holds_its_package_and_shares_no_module_with_the_solar_and_wind_chain():
    mods = set(phase_modules(PHASE))
    assert {
        "hydrology_forcing.pipeline",
        "hydrology_forcing.series",
        "hydrology_forcing.contracts",
    } <= mods
    assert not {
        m for m in mods if m.startswith(("climate_forcing", "technical_potential", "lcoe_modeling"))
    }
    for other in PHASE_CODE_ROOTS:
        if other not in (PHASE, "fleet_risk"):  # M1 reads the hydrology table and imports its path
            assert not {m for m in phase_modules(other) if m.startswith("hydrology_forcing")}, other


def test_a_calculation_edit_of_the_hydrology_module_changes_its_fingerprint_and_no_other(
    source_copy,
):
    before = _all(source_copy)
    _edit(
        source_copy / "hydrology_forcing" / "series.py",
        "    mean = np.where(full, num / w.sum(), np.nan)\n",
        "    mean = np.where(full, num / w.sum() * 1.0001, np.nan)\n",
    )
    after = _all(source_copy)
    assert {p for p in before if before[p] != after[p]} == {PHASE, "fleet_risk"}


def test_an_edit_of_the_solar_and_wind_forcing_does_not_change_the_hydrology_fingerprint(
    source_copy,
):
    before = _all(source_copy)
    _edit(
        source_copy / "climate_forcing_v2" / "series.py",
        '    return da.groupby("time.year").mean("time", dtype="float64").mean("year")',
        '    return da.groupby("time.year").mean("time", dtype="float64").mean("year") * 1.0',
    )
    after = _all(source_copy)
    assert before[PHASE] == after[PHASE]


def test_a_docstring_or_comment_edit_changes_nothing(source_copy):
    before = _all(source_copy)
    _edit(
        source_copy / "hydrology_forcing" / "contracts.py",
        '"""Identity of the hydrological ensemble and the schema of the `hydrology_forcing` table."""',
        '"""Another docstring."""',
    )
    assert before == _all(source_copy)
