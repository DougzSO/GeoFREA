"""The layout of the outputs (A-08): `outputs/<ISO3>/<phase_name>/{data|tables|figures|maps}`, the summary and the manifest, built by
`core/paths.py` and `core/scale.py` only.

Each reader that would fail without a message when a file moves has one test here.
"""

from __future__ import annotations

import io
import json
import re
import tokenize
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image
from pydantic import BaseModel

import main
from geofrea.core import paths as core_paths
from geofrea.core import scale as core_scale
from geofrea.core.deferred_check import reference_file
from geofrea.core.reference_store import ReferenceStore
from geofrea.core.scale import SCALE_SUFFIX, use_scale
from geofrea.data_quality_audit import audit
from geofrea.lcoe_modeling import inputs as lcoe_inputs
from geofrea.overview import diagnostic
from geofrea.viz import figure_table, mapstyle

REPO = Path(__file__).resolve().parents[2]
SCALES = (("0p05deg", "__0p05", "manifest.json"), ("0p1deg", "__0p1", "manifest__0p1.json"))
PHASE_IDS = {row["id"] for row in yaml.safe_load((REPO / "config" / "phases.yaml").read_text(encoding="utf-8"))["phases"]}


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize(("scale", "suffix", "manifest"), SCALES)
def test_every_phase_has_one_folder_with_the_four_kinds_at_both_scales(data, scale, suffix, manifest):
    with use_scale(scale):
        for phase in sorted(PHASE_IDS):
            for kind in ("data", "tables", "figures", "maps"):
                assert core_paths.output_dir("PRT", phase, kind) == data / "outputs" / "PRT" / phase / kind
            assert core_paths.summary_path("PRT", phase) == data / "outputs" / "PRT" / phase / f"summary{suffix}.json"
        assert core_paths.manifest_path("PRT") == data / "outputs" / "PRT" / manifest
        assert core_paths.summary_path("PRT", "overview", outputs=data / "o") == data / "o" / "PRT" / "overview" / f"summary{suffix}.json"


def test_the_manifest_of_a_named_scale_does_not_depend_on_the_active_one(data):
    with use_scale("0p1deg"):
        assert core_paths.manifest_path("PRT", scale=core_scale.DEFAULT_SCALE).name == "manifest.json"


def test_the_old_folder_functions_are_gone():
    assert not hasattr(core_paths, "phase_dir")
    assert not hasattr(core_scale, "phase_directory_name")


@pytest.mark.parametrize(("scale", "suffix", "_manifest"), SCALES)
def test_each_figure_goes_to_the_folder_of_the_phase_that_draws_it(data, scale, suffix, _manifest):
    names = {
        "climate_maps": ("PRT_F4_climate-forcing-grid_solar.png", "maps", ""),
        "overview": ("PRT_F3_exclusion-contribution_central.png", "figures", ""),
        "potential_maps": ("PRT_F5_capacity-factor_wind_central_ref.png", "maps", ""),
        "lcoe_maps": ("PRT_F6_supply-curve_wind_central_ref.png", "figures", ""),
    }
    with use_scale(scale):
        for phase, (name, kind, sub) in names.items():
            assert figure_table.figure_target("PRT", phase, name) == data / "outputs" / "PRT" / phase / kind / sub
        member = "PRT_F4_forcing_GFDL-ESM4_SSP3-7.0_2041-2070.png"
        assert figure_table.figure_target("PRT", "climate_maps", member) == data / "outputs" / "PRT" / "climate_maps" / "maps" / "members"
        comparison = "ALL_F5_comparison_wind_land-scenarios_ref.png"
        assert figure_table.figure_target("ALL", "potential_maps", comparison) == data / "outputs" / "comparison" / "figures"


def _png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2, 2)).save(path)


@pytest.mark.parametrize(("scale", "suffix", "_manifest"), SCALES)
def test_the_index_of_a_phase_is_data_and_lists_its_maps_and_figures(data, scale, suffix, _manifest):
    other = next(s for _, s, _ in SCALES if s != suffix)
    phase = data / "outputs" / "PRT" / "overview"
    with use_scale(scale):
        written = [
            phase / "maps" / f"PRT_F4_hazard-context{suffix}.png",
            phase / "figures" / f"PRT_F3_exclusion-contribution_central{suffix}.png",
            phase / "maps" / "layers" / f"PRT_F2b_distance_grid{suffix}.png",
        ]
        for path in written:
            _png(path)
        _png(phase / "maps" / f"PRT_F2a_land-cover{other}.png")
        mapstyle.write_phase_indexes("PRT", "overview", written)
        top = json.loads((phase / "data" / f"figures_index{suffix}.json").read_text(encoding="utf-8"))
        layers = json.loads((phase / "data" / "layers" / f"figures_index{suffix}.json").read_text(encoding="utf-8"))
    assert sorted(e["file"] for e in top["figures"]) == sorted(p.name for p in written[:2])
    assert [e["file"] for e in layers["figures"]] == [written[2].name]
    assert not list(phase.rglob("maps/**/figures_index*"))
    assert not list(phase.rglob("figures/**/figures_index*"))


class _Output(BaseModel):
    country_code: str = "PRT"


@pytest.mark.parametrize(("scale", "suffix", "_manifest"), SCALES)
def test_a_summary_is_registered_in_the_folder_of_its_phase(data, scale, suffix, _manifest):
    registered = {}
    context = SimpleNamespace(
        country_code="PRT",
        outputs_dir=data / "outputs",
        register_artifact=lambda key, path, version: registered.__setitem__(key, path),
    )
    keys = {"layer_registry": "data_acquisition", "audit_report": "data_quality_audit", "aligned_rasters": "grid_alignment", "overview": "overview"}
    with use_scale(scale):
        for key in keys:
            main._register_json_artifact(context, key, _Output())
    for key, phase in keys.items():
        assert registered[key] == data / "outputs" / "PRT" / phase / f"summary{suffix}.json"
        assert registered[key].is_file()


def test_the_audit_report_has_no_date_in_its_name(data):
    path = audit._save_report("text", "PRT", data / "outputs")
    assert path == data / "outputs" / "PRT" / "data_quality_audit" / "tables" / "audit.txt"


def test_the_note_of_a_country_without_substation_finds_the_counts_of_f2a(data):
    candidates = data / "outputs" / "PRT" / "land_eligibility" / "data" / "candidates_wind__central__0p05.parquet"
    counts = data / "outputs" / "PRT" / "grid_alignment" / "data" / "poi_counts.json"
    counts.parent.mkdir(parents=True)
    counts.write_text(json.dumps({"total": 3, "excluded_no_voltage": 3, "eligible": 0}), encoding="utf-8")
    note = lcoe_inputs._no_substation_note(candidates)
    assert note is not None
    assert "OQ-086" in note


def test_the_aligned_layers_are_read_from_the_data_folder_of_f2a(data):
    expected = data / "outputs" / "PRT" / "grid_alignment" / "data" / "PRT_elevation_aligned.tif"
    assert diagnostic.aligned_path("PRT", "elevation") == expected


def _store(root: Path, files: dict[str, str]) -> ReferenceStore:
    store = ReferenceStore(root / "store")
    sources = {}
    for number, (rel, text) in enumerate(files.items()):
        source = root / f"source{number}.json"
        source.write_text(text, encoding="utf-8")
        sources[rel] = (source, None, {})
    store.publish_files("PRT", "r1", sources)
    return store


def test_a_summary_finds_the_reference_of_its_own_phase_and_not_of_another(data):
    rel = "outputs/PRT/{}/summary__0p05.json"
    store = _store(data, {rel.format("climate_maps"): '{"a": 1}', rel.format("overview"): '{"a": 2}'})
    after = data / "outputs" / "PRT" / "overview" / "summary__0p05.json"
    found = reference_file("overview", after, "PRT", lambda name: store.find("PRT", "r1", name))
    assert json.loads(found.read_text(encoding="utf-8")) == {"a": 2}


def test_a_summary_finds_a_reference_kept_under_the_name_of_its_key(data):
    store = _store(data, {"outputs/PRT/artifacts/audit_report.json": '{"a": 3}'})
    after = data / "outputs" / "PRT" / "data_quality_audit" / "summary__0p05.json"
    found = reference_file("audit_report", after, "PRT", lambda name: store.find("PRT", "r1", name))
    assert found is not None
    assert found.name == "audit_report.json"


# The files that may write these names as text: the two rule modules, and the files whose `manifest.json` is not the run manifest of a
# country (raw-data and checkpoint manifests, the rounds of the reference store).
_RULE_MODULES = {"core/paths.py", "core/scale.py"}
_OWN_DATA_ROOT = {"core/cache_integrity.py"}  # walks a data root given as an argument, not the one of the environment
_OTHER_MANIFESTS = {
    "core/checkpoint.py",
    "core/reference_store.py",
    "data_acquisition/fetchers/copernicus_dem30.py",
    "data_acquisition/fetchers/esa_worldcover.py",
}


def _code_strings(path: Path) -> list[tuple[int, str]]:
    """The string literals of a module that are not docstrings."""
    tokens = [t for t in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline)]
    skip = {tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT}
    kept = [t for t in tokens if t.type not in skip]
    out = []
    for i, token in enumerate(kept):
        if token.type != tokenize.STRING:
            continue
        starts_statement = i == 0 or kept[i - 1].type == tokenize.NEWLINE
        if not starts_statement:
            out.append((token.start[0], token.string))
    return out


def test_no_module_builds_an_output_path_by_hand():
    root = REPO / "src" / "geofrea"
    found = []
    for path in [*sorted(root.rglob("*.py")), REPO / "main.py"]:
        name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        if name in _RULE_MODULES:
            continue
        text = path.read_text(encoding="utf-8")
        folders = "artifacts|audit" if name in _OWN_DATA_ROOT else "artifacts|audit|outputs"
        found += [f"{name}: {m.group(0)}" for m in re.finditer(rf"""/\s*["'](?:{folders})["']""", text)]
        if name not in _OTHER_MANIFESTS:
            found += [f"{name}:{line} {s}" for line, s in _code_strings(path) if re.fullmatch(r"""["']manifest(__\w+)?\.json["']""", s)]
    assert found == []


def test_the_suffix_of_the_summary_follows_the_scale_in_every_phase():
    for scale, suffix in SCALE_SUFFIX.items():
        with use_scale(scale):
            assert core_scale.summary_file_name() == f"summary{suffix}.json"
