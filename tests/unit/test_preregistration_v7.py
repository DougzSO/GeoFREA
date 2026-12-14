"""The pre-registered subset version 7 (METHODOLOGY M-F7-13): what it covers and what moves its digest.

A copy of the code, the maintenance scripts and the extra configuration files stands in for the repository, and one thing at a time is changed in it.
"""

import ast
import json
import shutil
from pathlib import Path

import pytest

from geofrea.core import code_fingerprint as codefp
from geofrea.core import preregistration as prereg
from geofrea.core.config_fingerprint import CONFIG_FILES, TURBINES, DiskConfigSource

REPO_ROOT = Path(__file__).resolve().parents[2]
# files of config/ that are not part of the digest, by declaration
CONFIG_OUTSIDE = {"memory_budget.json", "country_names.yaml"}
SCRIPTS_OUTSIDE = {
    "affected_tests.py", "check_aligned_equivalence.py", "doc_sync.py", "doc_sync_hook.ps1", "find_decision.py", "freeze_v01_fixtures.py",
    "lint_docs.py", "list_expired_expected.py", "render_config_scope_matrix.py", "render_phase_tables.py", "status_sync.py",
}


@pytest.fixture(scope="module")
def pristine(tmp_path_factory) -> Path:
    tree = tmp_path_factory.mktemp("pristine")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "profiling")
    shutil.copytree(REPO_ROOT / "src" / "geofrea", tree / "src" / "geofrea", ignore=ignore)
    shutil.copytree(REPO_ROOT / "scripts" / "maintenance", tree / "scripts" / "maintenance", ignore=ignore)
    shutil.copytree(REPO_ROOT / "config", tree / "config")
    shutil.copy(REPO_ROOT / "main.py", tree / "main.py")
    shutil.copy(REPO_ROOT / prereg.LOCK_FILE, tree / prereg.LOCK_FILE)
    return tree


@pytest.fixture
def tree(pristine, tmp_path) -> Path:
    return Path(shutil.copytree(pristine, tmp_path / "tree"))


def _source(tree: Path) -> DiskConfigSource:
    config = tree / "config"
    return DiskConfigSource({k: config / name for k, name in CONFIG_FILES.items()}, config / TURBINES)


def _keys(tree: Path, version: int = prereg.SUBSET_VERSION) -> dict[str, str]:
    return prereg.live_digests(["PRT"], _source(tree), tree, version=version).keys["PRT"]


@pytest.fixture(scope="module")
def base(pristine) -> dict[str, str]:
    return _keys(pristine)


def _moved(base: dict[str, str], tree: Path) -> set[str]:
    live = _keys(tree)
    return {k for k in set(base) | set(live) if base.get(k) != live.get(k)}


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


@pytest.mark.unit
def test_every_module_config_file_and_maintenance_script_is_covered_or_declared_outside():
    partition = prereg.module_partition()
    listed = [name for group in partition.values() for name in group]
    every = set(codefp._package_files(REPO_ROOT / "src" / "geofrea", ""))
    assert sorted(listed) == sorted(every)
    assert {"core.orchestrator", "core.phase_registry", "core.cache_key", "core.deferred_check"} <= set(partition["wiring"])
    assert all(name.startswith(("viz", "results_synthesis", "overview")) or "figure" in name or "map" in name or "display" in name
               for name in partition["presentation"] if name != "core.artifact_reader")
    scripts = {p.name for p in (REPO_ROOT / "scripts" / "maintenance").iterdir() if p.is_file()}
    covered = {Path(p).name for p in (*prereg.MAINTENANCE_SCRIPTS, *prereg.GENERATOR_SCRIPTS)}
    assert scripts == covered | SCRIPTS_OUTSIDE and not covered & SCRIPTS_OUTSIDE
    read = set(CONFIG_FILES.values()) | {Path(p).name for p in prereg.EXTRA_CONFIG_FILES}
    files = {p.name for p in (REPO_ROOT / "config").iterdir() if p.is_file()}
    assert files == read | CONFIG_OUTSIDE


@pytest.mark.unit
def test_the_scientific_phases_are_every_phase_with_code_but_the_ones_that_draw():
    drawing = codefp.PRESENTATION_PHASES | {"results_synthesis"}
    assert set(prereg.SCIENTIFIC_PHASES) == set(codefp.PHASE_CODE_ROOTS) - drawing
    keys = prereg.subset_values("PRT", _source(REPO_ROOT))
    for phase in prereg.SCIENTIFIC_PHASES:
        assert keys[f"code:{phase}"] == codefp.code_fingerprint(phase), phase  # the algorithm of the manifest, not another one
        assert f"config_fingerprint:{phase}" in keys


@pytest.mark.unit
def test_version_7_holds_every_key_of_version_6_with_the_same_value(pristine, base):
    six = _keys(pristine, version=6)
    assert set(six) < set(base)
    assert {k: base[k] for k in six} == six
    assert not any(k.startswith(("code:", "environment:", "config_fingerprint:", "file:", "generator:")) for k in six)
    with pytest.raises(ValueError, match="subset version 5"):
        prereg.subset_values("PRT", _source(pristine), pristine, version=5)


@pytest.mark.unit
@pytest.mark.parametrize(
    "rel, expected",
    [
        ("src/geofrea/technical_potential/solar.py", "code:technical_potential"),
        ("src/geofrea/climate_forcing_v2/factors.py", "code:climate_forcing"),
        ("src/geofrea/adaptive_expansion/pipeline.py", "code:adaptive_expansion"),
        ("src/geofrea/core/orchestrator.py", "code:wiring"),
        ("src/geofrea/core/phase_registry.py", "code:wiring"),
        ("src/geofrea/core/preregistration.py", "code:generator"),
        ("main.py", "code:entry_point"),
        ("scripts/maintenance/preregistration_digest.py", "code:generator"),
        ("scripts/maintenance/rebaseline_config_fingerprint.py", "code:maintenance"),
    ],
)
def test_a_change_of_code_or_orchestration_moves_its_key(base, tree, rel, expected):
    _append(tree / rel, "\n_PROBE = 1\n")
    assert expected in _moved(base, tree)


@pytest.mark.unit
def test_a_comment_a_figure_module_and_a_write_mechanic_move_nothing(base, tree):
    _append(tree / "src/geofrea/technical_potential/solar.py", "\n# a comment\n")
    _append(tree / "main.py", "\n# a comment\n")
    for rel in ("viz/charts.py", "technical_potential/maps.py", "results_synthesis/runner.py", "core/atomic_io.py", "core/run_logging.py"):
        _append(tree / "src" / "geofrea" / rel, "\n_PROBE = 1\n")
    assert _moved(base, tree) == set()


@pytest.mark.unit
def test_a_change_of_a_parameter_a_manifest_or_an_extra_file_moves_its_key(base, tree):
    params = tree / "config" / "parameters.json"
    data = json.loads(params.read_text(encoding="utf-8"))
    data["countries"]["PRT"]["connection"]["transmission_loss_per_km_sensitivity"]["value"] = 0.00045
    params.write_text(json.dumps(data), encoding="utf-8")
    _append(tree / "config" / "hypotheses.yaml", "extra: 1\n")
    phases = tree / "config" / "phases.yaml"
    phases.write_text(phases.read_text(encoding="utf-8").replace("code: F7,", "code: F9,"), encoding="utf-8")
    moved = _moved(base, tree)
    assert {"config_fingerprint:lcoe_modeling", "file:config/hypotheses.yaml", "file:config/phases.yaml"} <= moved
    assert not any(k.startswith("code:") for k in moved)


@pytest.mark.unit
def test_the_raw_input_manifests_move_their_key(pristine):
    six = _source(pristine)
    manifests = pristine.parent / "raw_inputs_probe"
    shutil.copytree(REPO_ROOT / "config" / "raw_inputs", manifests, dirs_exist_ok=True)
    before = prereg.subset_values("PRT", six, pristine, version=6)
    path = manifests / "PRT.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"] = doc["entries"][1:]
    path.write_text(json.dumps(doc), encoding="utf-8")
    six.raw_inputs_dir = manifests
    after = prereg.subset_values("PRT", six, pristine, version=6)
    assert [k for k in before if before[k] != after[k]] == ["raw_inputs:PRT"]


@pytest.mark.unit
def test_the_lock_file_and_the_library_versions_move_the_environment_keys(base, tree, monkeypatch):
    _append(tree / prereg.LOCK_FILE, "# a note\n")
    assert _moved(base, tree) == {"environment:lock_file"}
    real = prereg._package_version
    monkeypatch.setattr(prereg, "_package_version", lambda name: "0.0" if name == "numpy" else real(name))
    assert _moved(base, tree) == {"environment:lock_file", "environment:packages"}
    _append(tree / prereg.LOCK_FILE, "not-installed==1.0\n")
    assert "environment:lock_mismatch" in _moved(base, tree)
    assert any(line.startswith("not-installed: lock 1.0") for line in prereg.lock_differences(tree))
    (tree / prereg.LOCK_FILE).unlink()
    assert prereg.environment_values(tree)["environment:lock_file"] == "<absent>"


def _swap(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (old, text.count(old))
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.unit
@pytest.mark.parametrize(
    "old, new",
    [
        # a dependency of a scientific phase
        ('requires=frozenset({"members", "reference_grid"}),', 'requires=frozenset({"members"}),'),
        # a producer-consumer link
        ('produces=frozenset({"hydrology_forcing"}),', 'produces=frozenset({"hydrology_forcing", "other"}),'),
        # the guard of a decision phase
        ('produces=frozenset({"supply_gap"}),\n            preregistered=True,', 'produces=frozenset({"supply_gap"}),\n            preregistered=False,'),
        # what a scientific phase runs
        ("result = build_hydrology_forcing(context.country_code, root=context.outputs_dir)", "result = build_hydrology_forcing(context.country_code)"),
    ],
)
def test_a_change_of_the_scientific_flow_in_main_moves_the_entry_point(base, tree, old, new):
    _swap(tree / "main.py", old, new)
    assert _moved(base, tree) == {"code:entry_point"}


@pytest.mark.unit
def test_the_order_of_two_scientific_phases_moves_the_entry_point(base, tree):
    path = tree / "main.py"
    text = path.read_text(encoding="utf-8")
    a, b, c = (text.index(f'PhaseSpec(\n            name="{n}"') for n in ("fleet_risk", "supply_gap", "adaptive_expansion"))
    path.write_text(text[:a] + text[b:c] + text[a:b] + text[c:], encoding="utf-8")
    assert _moved(base, tree) == {"code:entry_point"}


@pytest.mark.unit
def test_a_change_of_what_only_draws_moves_nothing(base, tree):
    main = tree / "main.py"
    _swap(main, 'summarize=lambda out: f"{out.n_figures} figures",', 'summarize=lambda out: "figures",')
    _swap(main, "result = build_lcoe_maps(", "result = build_lcoe_maps(*(),")
    _swap(main, "build_comparison(compared, tuple(settings.run.technologies))", "build_comparison(compared, ())")
    _swap(tree / "config" / "phases.yaml", "name_en: Cost maps", "name_en: Maps of cost")
    assert _moved(base, tree) == set()


@pytest.mark.unit
def test_the_scientific_part_of_main_uses_nothing_that_was_taken_out_of_it():
    presentation = set(prereg.module_partition()["presentation"])
    source, removed = prereg.scientific_entry_source((REPO_ROOT / "main.py").read_text(encoding="utf-8"), presentation)
    used = {node.id for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Name)}
    assert removed >= prereg.ENTRY_PRESENTATION_FUNCTIONS
    assert used & removed == prereg.ENTRY_PRESENTATION_HOOKS


@pytest.mark.unit
def test_the_official_scope_moves_the_digest(base, tree):
    _swap(tree / "config" / "official_scope.yaml", "countries: [BRA, IND, PRT]", "countries: [BRA, PRT]")
    assert _moved(base, tree) == {"file:config/official_scope.yaml"}
