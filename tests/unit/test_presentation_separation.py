"""Traceability of the computational and the presentation fingerprints (A-02, DEC-146): which change stales which phase."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import geofrea
from geofrea.core import code_fingerprint as cf
from geofrea.core import code_rebaseline as rb
from geofrea.core.config_fingerprint import (
    CONFIG_FILES,
    TURBINES,
    DiskConfigSource,
    config_fingerprint,
)
from geofrea.core.orchestrator import PhaseManifestEntry, RunManifest
from geofrea.lcoe_modeling.maps import STATISTICS
from geofrea.viz import figure_table

pytestmark = pytest.mark.unit

SRC = Path(geofrea.__file__).resolve().parent
REPO = SRC.parents[1]
COMPUTATIONAL = sorted(set(cf.PHASE_CODE_ROOTS) - cf.PRESENTATION_PHASES)
DRAWING = {"figures", "maps", "map_raster", "absolute_maps", "display_layers", "state_figures", "question_figures"}
SPLITS = {
    "land_eligibility": (cf.LAND_ELIGIBILITY_NUMERIC_MODULES, cf.LAND_ELIGIBILITY_FIGURE_MODULES),
    "lcoe_modeling": (cf.LCOE_NUMERIC_MODULES, cf.LCOE_FIGURE_MODULES),
    "climate_forcing": (cf.CLIMATE_FORCING_NUMERIC_MODULES, cf.CLIMATE_FORCING_FIGURE_MODULES),
    "climate_forcing_v2": (cf.CLIMATE_FORCING_V2_NUMERIC_MODULES, cf.CLIMATE_FORCING_V2_FIGURE_MODULES),
}
# modules no phase runs: acquisition scripts (their files enter the phases through hashes), infrastructure of the run, and the example gallery
NOT_IN_ANY_PHASE = {
    *(f"climate_acquisition.{m}" for m in ("__main__", "download", "global_source", "local_copy", "plan", "progress", "validate")),
    *(f"core.{m}" for m in ("artifact_json", "code_rebaseline", "config_rebaseline", "country_guard", "downloads")),
    *(f"core.{m}" for m in ("function_fingerprint", "memory_cap", "preregistration", "production")),
    "viz.examples",
}


@pytest.fixture
def source_copy(tmp_path) -> Path:
    target = tmp_path / "geofrea"
    shutil.copytree(SRC, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def _prints(root: Path) -> dict[str, str]:
    return {p: cf.code_fingerprint(p, root) for p in cf.PHASE_CODE_ROOTS}


def _edited(root: Path, module: str, edit) -> set[str]:
    """The phases whose fingerprint changes when `edit` rewrites the text of `module`; the file is put back."""
    path = root.joinpath(*module.split(".")).with_suffix(".py")
    original = path.read_bytes()
    before = _prints(root)
    path.write_bytes(edit(original.decode("utf-8")).encode("utf-8"))
    after = _prints(root)
    path.write_bytes(original)
    return {p for p in before if before[p] != after[p]}


def _append(root: Path, module: str) -> set[str]:
    return _edited(root, module, lambda text: text + "\n_TRACE = 1\n")


def test_the_three_identifiers_of_the_envelope_and_their_columns():
    assert STATISTICS == {"nominal": "lcoe_nominal", "envlow": "lcoe_envelope_low", "envhigh": "lcoe_envelope_high"}
    for stat in ("nominal", "envlow", "envhigh"):
        assert figure_table.matching_types(f"PRT_F6_lcoe-{stat}_wind_central_ref.png")
    for stat in ("p10", "p50", "p90"):
        assert not figure_table.matching_types(f"PRT_F6_lcoe-{stat}_wind_central_ref.png")


def test_the_legacy_validator_still_reads_the_historical_columns():
    text = (REPO / "scripts" / "audit" / "validate_f5_f6_f4v2.py").read_text(encoding="utf-8")
    assert all(name in text for name in ("lcoe_p10", "lcoe_p50", "lcoe_p90"))


@pytest.mark.parametrize("package", sorted(SPLITS))
def test_every_module_of_a_mixed_package_is_numeric_or_figure_and_none_is_both(package):
    numeric, figures = map(set, SPLITS[package])
    assert numeric | figures == {p.stem for p in (SRC / package).glob("*.py") if p.stem != "__init__"}
    assert not numeric & figures


@pytest.mark.parametrize("phase", COMPUTATIONAL)
def test_a_computational_phase_reaches_no_presentation_module(phase):
    modules = cf.phase_modules(phase)
    assert not [m for m in modules if m.startswith("viz.")]
    # `results_synthesis.maps` is a module of F8 itself: it imports no viz module
    assert not [m for m in modules if m.split(".")[-1] in DRAWING and not m.startswith("results_synthesis.")]


def test_every_module_is_fingerprinted_or_declared_outside_every_phase():
    every = set()
    for path in cf.SRC_ROOT.rglob("*.py"):
        parts = list(path.relative_to(cf.SRC_ROOT).with_suffix("").parts)
        every.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    covered = {m for p in cf.PHASE_CODE_ROOTS for m in cf.phase_modules(p)}
    outside = every - covered - cf.INFRASTRUCTURE_MODULES - cf.FINGERPRINT_EXEMPT_MODULES - {""}
    assert outside == NOT_IN_ANY_PHASE


@pytest.mark.parametrize("module", [f"climate_forcing_v2.{m}" for m in cf.CLIMATE_FORCING_V2_NUMERIC_MODULES])
def test_every_numeric_module_of_the_v2_chain_stales_climate_forcing(source_copy, module):
    assert "climate_forcing" in _append(source_copy, module)


def test_the_v2_hazard_code_stales_hazard_context(source_copy):
    assert {"climate_forcing", "hazard_context"} <= _append(source_copy, "climate_forcing_v2.pipeline")


@pytest.mark.parametrize(
    "module",
    [
        "viz.mapstyle",
        "viz.context",
        "climate_forcing.figures",
        "climate_forcing.maps",
        "climate_forcing_v2.maps",
        "lcoe_modeling.maps",
        "land_eligibility.figures",
    ],
)
def test_a_drawing_change_stales_no_computational_phase(source_copy, module):
    stale = _append(source_copy, module)
    assert stale and stale <= cf.PRESENTATION_PHASES


def test_a_computational_change_stales_the_results_and_the_figures_that_import_them(source_copy):
    assert "lcoe_modeling" in _append(source_copy, "lcoe_modeling.pipeline")
    assert {"land_eligibility", "overview"} <= _append(source_copy, "land_eligibility.eligibility")


@pytest.mark.parametrize(
    "old, new, expected",
    [
        ("(?:envlow|envhigh)", "(?:low|high)", {"lcoe_maps"}),
        ('"F4_hazard-context"', '"F4_hazards"', {"overview"}),
        ('f"F5_capacity-factor_', 'f"F5_cf_', {"potential_maps"}),
        ('ALL_COUNTRIES = "ALL"', 'ALL_COUNTRIES = "AAA"', set(cf.PRESENTATION_PHASES)),
    ],
)
def test_a_row_of_the_figure_table_stales_its_phase_only(source_copy, old, new, expected):
    def edit(text: str) -> str:
        assert text.count(old) == 1, (old, text.count(old))
        return text.replace(old, new)

    assert _edited(source_copy, "viz.figure_table", edit) == expected


def test_a_drawing_module_writes_the_rows_of_its_own_phase_only():
    owner = {
        "climate_forcing/figures.py": "climate_maps",
        "land_eligibility/figures.py": "overview",
        "overview/figures.py": "overview",
        "lcoe_modeling/maps.py": "lcoe_maps",
        "technical_potential/absolute_maps.py": "potential_maps",
        "technical_potential/maps.py": "potential_maps",
        "technical_potential/question_figures.py": "potential_maps",
    }
    call = re.compile(r'(?:figure_path|figure_target|write_phase_indexes)\(\s*[^,()]+,\s*"(\w+)"')
    found = {p.relative_to(SRC).as_posix(): set(call.findall(p.read_text(encoding="utf-8"))) for p in SRC.rglob("*.py")}
    assert {name for name, phases in found.items() if phases} == set(owner)
    for name, phase in owner.items():
        assert found[name] == {phase}, name


@pytest.mark.parametrize(
    "key, value, stale", [("gcms", ["gfdl-esm4"], True), ("manifest_file", "other.yaml", True), ("layout", {}, False)]
)
def test_the_acquisition_keys_the_v2_chain_reads_are_in_the_configuration_fingerprint(tmp_path, key, value, stale):
    config = tmp_path / "config"
    shutil.copytree(REPO / "config", config)
    source = DiskConfigSource({k: config / name for k, name in CONFIG_FILES.items()}, config / TURBINES)
    before = {p: config_fingerprint(p, "PRT", source) for p in ("climate_forcing", "hazard_context", "technical_potential")}
    path = config / "climate_acquisition.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document[key] = value
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    after = {p: config_fingerprint(p, "PRT", source) for p in before}
    assert {p for p in before if before[p] != after[p]} == ({"climate_forcing", "hazard_context"} if stale else set())


TABLE = """FIGURE_TYPES = (
    FigureType(1, "overview", "{own}"),
    FigureType(2, "lcoe_maps", "{other}"),
)
"""


@pytest.mark.parametrize("own, other, proved", [("a", "envlow", True), ("z", "b", False)])
def test_the_rebaseline_adopts_the_row_scope_only_when_the_rows_of_the_phase_are_unchanged(tmp_path, own, other, proved):
    """In a throwaway git repository under `tmp_path`: the run recorded the fingerprint of the whole table, then the table changed."""
    root = tmp_path / "repo"
    src = root / "src" / "geofrea"
    (src / "viz").mkdir(parents=True)
    (src / "overview").mkdir()
    for package in (src, src / "viz", src / "overview"):
        (package / "__init__.py").write_text("", encoding="utf-8")
    (src / "overview" / "figures.py").write_text(
        "from geofrea.viz import figure_table\n\n\ndef build_overview():\n    return figure_table\n", encoding="utf-8"
    )
    table = src / "viz" / "figure_table.py"
    table.write_text(TABLE.format(own="a", other="b"), encoding="utf-8")

    def git(*args: str, date: str = "2026-01-01T00:00:00+00:00") -> None:
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args]
        subprocess.run(command, cwd=root, env=env, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "run")
    recorded = cf.closure_fingerprint(("overview",), src)  # the value of a run made before the row scope
    table.write_text(TABLE.format(own=own, other=other), encoding="utf-8")
    git("commit", "-q", "-a", "-m", "edit", date="2026-03-01T00:00:00+00:00")
    started = "2026-02-01T00:00:00+00:00"
    entry = PhaseManifestEntry(
        phase="overview", status="success", output=None, error=None, started_at=started, finished_at=started, code_fingerprint=recorded
    )
    manifest = RunManifest(run_id="r" * 8, dirty=False, country_code="PRT", phases={"overview": entry})
    arguments = {
        "new_src_root": src,
        "new_roots": ("overview",),
        "entry": rb.EntryPoint("overview.figures", "build_overview"),
        "old_roots": lambda _src, _phase: ("overview",),
        "new_commit": "c" * 40,
        "new_tree_dirty": False,
    }
    if proved:
        proof = rb.prove(root, manifest, "overview", **arguments)
        assert proof.previous_fingerprint == recorded
        assert proof.new_fingerprint == cf.phase_closure_fingerprint("overview", ("overview",), src)
    else:
        with pytest.raises(rb.RebaselineRefused, match="changed"):
            rb.prove(root, manifest, "overview", **arguments)
