"""The pre-registered subset, its digest and the guard of F6 and F7 (DEC-081 item g, COMMAND 155B).

The tag `prereg-v1` is created once by the author (COMMAND 162T). These tests never create it in this repository: they build a temporary git
repository with an annotated tag whose message is the one `scripts/maintenance/preregistration_digest.py` prints, and a copy of `config/` that they alter.
"""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel, ConfigDict

from geofrea.core import input_integrity
from geofrea.core import preregistration as prereg
from geofrea.core.config_fingerprint import CONFIG_FILES, TURBINES, DiskConfigSource
from geofrea.core.config_loader import load_parameters
from geofrea.core.orchestrator import Orchestrator, PhaseSpec

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / "config"
REBASELINE = REPO_ROOT / "scripts" / "maintenance" / "rebaseline_config_fingerprint.py"
COUNTRIES = ["PRT", "IND", "BRA"]
_GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "-c", "tag.gpgSign=false"]


def _source(config_dir: Path) -> DiskConfigSource:
    return DiskConfigSource({k: config_dir / name for k, name in CONFIG_FILES.items()}, config_dir / TURBINES)


@pytest.fixture
def config_copy(tmp_path):
    target = tmp_path / "config"
    shutil.copytree(CONFIG, target)
    _pin_test_manifest(tmp_path, target)
    return target


def _entry(sha: str, **extra) -> dict:
    return {"country": "PRT", "gcm": "gfdl-esm4", "scenario": "ssp126", "variable": "tas", "period": [2041, 2050], "size_bytes": 1, "sha256": sha, **extra}


def _pin_test_manifest(tmp_path: Path, config_dir: Path) -> Path:
    """A one-entry acquisition manifest and, in the config copy, the pin of its identity."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "entries": {"a.nc": _entry("0" * 64)}}), encoding="utf-8")
    path = config_dir / "climate_acquisition.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["manifest_pin"] = prereg.manifest_identity(manifest)
    soc = tmp_path / doc["manifest_2015soc_file"]
    soc.write_text(json.dumps({"schema_version": 1, "entries": {"d.nc": _entry("2" * 64)}}), encoding="utf-8")
    doc["manifest_2015soc_pin"] = prereg.manifest_identity(soc)
    registry = tmp_path / doc["hazard_registry_file"]
    registry.write_text(json.dumps({"entries": {"k": {"source_sha256": "3" * 64}}}), encoding="utf-8")
    doc["hazard_registry_pin"] = prereg.registry_identity(registry)
    gust = {f"era5/{iso}/fg10": {"reduced_sha256": sha} for iso, sha in doc["era5_gust_sha256"].items()}
    (tmp_path / prereg.ERA5_REGISTRY).write_text(json.dumps({"entries": gust}), encoding="utf-8")
    (tmp_path / doc["manifest_file"]).write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return tmp_path / doc["manifest_file"]


def _git(repo: Path, *args: str, stdin: str | None = None) -> None:
    subprocess.run([*_GIT, "-C", str(repo), *args], input=stdin, text=True, check=True, capture_output=True)


def _repo(tmp_path: Path, config_dir: Path | None, *, annotated: bool = True) -> Path:
    """A temporary git repository with one commit and, when `config_dir` is given, the tag `prereg-v2` carrying the digest of that config."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README").write_text("x", encoding="utf-8")
    _git(repo, "add", "README")
    _git(repo, "commit", "-q", "-m", "first")
    if config_dir is not None:
        message = prereg.tag_message(prereg.live_digests(COUNTRIES, _source(config_dir)))
        if annotated:
            _git(repo, "tag", "-a", prereg.TAG_NAME, "-F", "-", stdin=message)
        else:
            _git(repo, "tag", prereg.TAG_NAME)
    return repo


def _edit(config_dir: Path, name: str, old: str, new: str) -> None:
    path = config_dir / name
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (name, old, text.count(old))
    path.write_text(text.replace(old, new), encoding="utf-8")


def _change_prt_subset_value(config_dir: Path) -> None:
    """The start of the sensitivity window moves by one year: a value of the subset is changed after the tag."""
    _edit(config_dir, "experiments.yaml", "    start_year: 2071", "    start_year: 2072")


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int


DECISION = "decision_phase"  # a phase declared `preregistered`, as the new F7 and M1 to M3 will be


def _phase(name: str, calls: list[str], *, preregistered: bool = True) -> PhaseSpec:
    def run(context):
        calls.append(name)
        return _Out(value=1)

    return PhaseSpec(name=name, output_model=_Out, run=run, preregistered=preregistered)


def _orchestrator(tmp_path: Path, iso: str, phase: str, config_dir: Path, repo: Path) -> Orchestrator:
    source = _source(config_dir)
    params = load_parameters(CONFIG / "parameters.json").countries.get(iso)
    return Orchestrator(
        outputs_dir=tmp_path / "outputs",
        country_code=iso,
        country_params=params,
        target_phases=[phase],
        rerun_phases=[],
        run_id="run-1",
        methodology_version="test-1.0.0",
        dirty=False,
        preregistration_guard=lambda _name: prereg.verify(iso, source, repo, records_dir=tmp_path),
    )


# --- the cases of the guard -------------------------------------------------------------------------------


@pytest.mark.unit
def test_a_subset_equal_to_the_tag_passes_and_the_manifest_records_both_digests(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    calls: list[str] = []
    orchestrator = _orchestrator(tmp_path, "PRT", DECISION, config_copy, repo)

    orchestrator.run([_phase(DECISION, calls)])

    assert calls == [DECISION]
    live = prereg.live_digests(["PRT"], _source(config_copy)).countries["PRT"]
    record = orchestrator.manifest.preregistration
    assert record is not None and (record.digest_live, record.digest_tag) == (live, live)
    on_disk = json.loads(orchestrator.manifest_path.read_text(encoding="utf-8"))
    assert on_disk["preregistration"] == {"digest_live": live, "digest_tag": live}


@pytest.mark.unit
def test_a_subset_changed_after_the_tag_makes_a_decision_phase_refuse_and_names_the_key(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    _change_prt_subset_value(config_copy)
    calls: list[str] = []
    orchestrator = _orchestrator(tmp_path, "PRT", DECISION, config_copy, repo)

    orchestrator.run([_phase(DECISION, calls)])

    assert calls == []  # the phase did not run
    entry = orchestrator.manifest.phases[DECISION]
    assert entry.status == "failed"
    assert "experiments:windows.sensitivity" in (entry.error or "")
    assert orchestrator.manifest.preregistration is None


@pytest.mark.unit
def test_the_rebaseline_script_refuses_a_changed_subset_when_the_tag_exists(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    _change_prt_subset_value(config_copy)

    done = subprocess.run(
        [sys.executable, str(REBASELINE), "--change", "scope-127-f2a-f3", "--countries", "PRT", "--repo", str(repo), "--config-dir", str(config_copy)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 1
    assert "REFUSED" in done.stdout and "differs from the tag prereg-v2" in done.stdout
    assert "windows.sensitivity" in done.stdout


@pytest.mark.unit
def test_without_the_tag_the_rebaseline_has_no_subset_check_and_with_an_equal_subset_it_has_no_conflict(tmp_path, config_copy):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    without = _repo(tmp_path / "a", None)
    assert prereg.tag_conflict(COUNTRIES, _source(config_copy), without) is None
    with_tag = _repo(tmp_path / "b", config_copy)
    assert prereg.tag_conflict(COUNTRIES, _source(config_copy), with_tag) == []


@pytest.mark.unit
def test_real_data_without_the_tag_makes_a_decision_phase_refuse(tmp_path, config_copy):
    repo = _repo(tmp_path, None)
    calls: list[str] = []
    orchestrator = _orchestrator(tmp_path, "PRT", DECISION, config_copy, repo)

    orchestrator.run([_phase(DECISION, calls)])

    assert calls == []
    entry = orchestrator.manifest.phases[DECISION]
    assert entry.status == "failed" and "prereg-v2" in (entry.error or "") and "does not exist" in (entry.error or "")


@pytest.mark.unit
def test_synthetic_true_passes_without_the_tag_and_records_nothing(tmp_path, config_copy):
    repo = _repo(tmp_path, None)
    calls: list[str] = []
    orchestrator = _orchestrator(tmp_path, "ZZZ", DECISION, config_copy, repo)

    orchestrator.run([_phase(DECISION, calls)])

    assert calls == [DECISION]
    assert orchestrator.manifest.phases[DECISION].status == "success"
    assert orchestrator.manifest.preregistration is None


# --- the rest of the contract ---------------------------------------------------------------------------------------


@pytest.mark.unit
def test_the_guard_covers_the_phases_declared_preregistered_and_no_other_phase(tmp_path, config_copy):
    repo = _repo(tmp_path, None)  # no tag: a preregistered phase is refused, any other runs, F6 included
    for phase, preregistered in ((DECISION, True), ("lcoe_modeling", False), ("technical_potential", False)):
        calls: list[str] = []
        (tmp_path / phase).mkdir()
        orchestrator = _orchestrator(tmp_path / phase, "PRT", phase, config_copy, repo)
        orchestrator.run([_phase(phase, calls, preregistered=preregistered)])
        assert (calls == []) is preregistered, phase


@pytest.mark.unit
def test_a_lightweight_tag_is_refused_because_it_carries_no_digest(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy, annotated=False)
    with pytest.raises(prereg.PreregistrationError, match="lightweight"):
        prereg.verify("PRT", _source(config_copy), repo)


@pytest.mark.unit
def test_a_country_the_tag_does_not_list_is_refused(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    _git(repo, "tag", "-d", prereg.TAG_NAME)
    message = prereg.tag_message(prereg.live_digests(["PRT"], _source(config_copy)))
    _git(repo, "tag", "-a", prereg.TAG_NAME, "-F", "-", stdin=message)
    with pytest.raises(prereg.PreregistrationError, match="does not register IND"):
        prereg.verify("IND", _source(config_copy), repo)


@pytest.mark.unit
def test_the_message_of_the_tag_round_trips():
    digests = prereg.live_digests(COUNTRIES, _source(CONFIG))
    parsed = prereg.parse_tag_message(prereg.tag_message(digests))
    assert parsed.subset_version == prereg.SUBSET_VERSION
    assert parsed.aggregate == digests.aggregate
    assert parsed.countries == digests.countries
    assert parsed.keys == digests.keys
    assert prereg.aggregate_digest(parsed.countries) == digests.aggregate


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "old", "new", "moves"),
    [
        ("experiments.yaml", "    start_year: 2071", "    start_year: 2072", True),
        ("experiments.yaml", "  enrichment_lowest_deciles: [1, 2, 3]", "  enrichment_lowest_deciles: [1, 2]", True),  # read by external_validation
    ],
)
def test_the_subset_moves_with_a_registered_key_and_not_with_another(config_copy, name, old, new, moves):
    text = (config_copy / name).read_text(encoding="utf-8")
    if text.count(old) != 1:  # a key the file does not hold in that form: the case is about the others
        pytest.skip(f"{old!r} is not unique in {name}")
    before = prereg.live_digests(["PRT"], _source(config_copy)).aggregate
    _edit(config_copy, name, old, new)
    after = prereg.live_digests(["PRT"], _source(config_copy)).aggregate
    assert (before != after) is moves


@pytest.mark.unit
def test_the_parameter_sensitivities_and_the_discount_rate_range_are_in_the_subset(config_copy):
    """`transmission_loss_per_km_sensitivity`, `hot_zone_sensitivity`, `poi_sensitivity_threshold_kv` and the range of `discount_rate` ."""
    keys = prereg.subset_values("PRT", _source(config_copy))
    names = " ".join(keys)
    for needed in ("hot_zone_sensitivity", "transmission_loss_per_km_sensitivity", "poi_sensitivity_threshold_kv", "discount_rate.range", "windows.sensitivity"):
        assert needed in names, needed
    selected = prereg.subset_values("PRT", _source(config_copy), version=6)
    assert "land_availability" not in " ".join(selected)  # not a selector: it is frozen through the fingerprints of the phases that read it
    base = prereg.live_digests(["PRT"], _source(config_copy)).aggregate
    data = json.loads((config_copy / "parameters.json").read_text(encoding="utf-8"))
    data["countries"]["PRT"]["connection"]["transmission_loss_per_km_sensitivity"]["value"] = 0.00045
    (config_copy / "parameters.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    assert prereg.live_digests(["PRT"], _source(config_copy)).aggregate != base


@pytest.mark.unit
def test_a_value_no_phase_and_no_selector_reads_does_not_move_the_digest(config_copy):
    before = prereg.live_digests(COUNTRIES, _source(config_copy)).aggregate
    _edit(config_copy, "settings.yaml", "keep_awake: true", "keep_awake: false")
    assert prereg.live_digests(COUNTRIES, _source(config_copy)).aggregate == before


@pytest.mark.unit
def test_a_test_fixture_country_is_synthetic_and_a_real_one_is_not():
    source = _source(CONFIG)
    assert prereg.is_synthetic("ZZZ", source)
    assert not any(prereg.is_synthetic(iso, source) for iso in COUNTRIES)
    assert set(prereg.registered_countries(source)) == set(COUNTRIES)
    assert "ZZZ" not in prereg.registered_countries(source)


@pytest.mark.unit
@pytest.mark.parametrize(
    "key, value",
    [
        ("gcms", ["gfdl-esm4"]),
        ("scenarios", ["ssp126"]),
        ("reference_window", {"start": 1996, "end": 2014}),
        ("future_window", {"start": 2031, "end": 2060}),
        ("extra_future_windows", []),
        ("manifest_file", "other.json"),
        ("manifest_2015soc_file", "other.json"),
        ("manifest_2015soc_pin", {"schema_version": 1, "entries": 1, "content_sha256": "f" * 64}),
        ("hazard_registry_file", "other.json"),
        ("hazard_registry_pin", {"entries": 1, "content_sha256": "f" * 64}),
        ("era5_gust_sha256", {"PRT": "f" * 64}),
        ("manifest_pin", {"schema_version": 1, "entries": 1, "content_sha256": "f" * 64}),
    ],
)
def test_what_defines_the_climate_products_is_in_the_subset(config_copy, key, value):
    before = prereg.live_digests(["PRT"], _source(config_copy)).aggregate
    path = config_copy / "climate_acquisition.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc[key] = value
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert prereg.live_digests(["PRT"], _source(config_copy)).aggregate != before


@pytest.mark.unit
def test_operational_settings_and_paths_are_outside_the_subset(config_copy):
    before = prereg.live_digests(["PRT"], _source(config_copy)).aggregate
    path = config_copy / "climate_acquisition.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc.update(data_api="x", files_api="x", files_base="x", plan_file="x.json", layout={}, local_source_country="PRT", download={"retries": 1})
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert prereg.live_digests(["PRT"], _source(config_copy)).aggregate == before


@pytest.mark.unit
def test_the_manifest_identity_ignores_local_paths_access_times_and_urls_and_follows_the_content(tmp_path):
    def identity(entry: dict) -> dict:
        path = tmp_path / "m.json"
        path.write_text(json.dumps({"schema_version": 1, "entries": {"a.nc": entry}}), encoding="utf-8")
        return prereg.manifest_identity(path)

    base = identity(_entry("0" * 64, effective_source="D:/a", accessed_utc="2026-01-01", url="u1"))
    assert identity(_entry("0" * 64, effective_source="E:/b", accessed_utc="2027-01-01", url="u2")) == base
    assert identity(_entry("1" * 64))["content_sha256"] != base["content_sha256"]


@pytest.mark.unit
def test_a_decision_phase_refuses_a_manifest_that_is_not_the_pinned_one(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    source, manifest = _source(config_copy), tmp_path / "isimip3b_v2_manifest.json"
    assert prereg.verify("PRT", source, repo, records_dir=tmp_path) is not None
    manifest.write_text(json.dumps({"schema_version": 1, "entries": {"a.nc": _entry("1" * 64)}}), encoding="utf-8")
    with pytest.raises(prereg.PreregistrationError, match="content_sha256"):
        prereg.verify("PRT", source, repo, records_dir=tmp_path)
    manifest.unlink()
    with pytest.raises(prereg.PreregistrationError, match="not on disk"):
        prereg.verify("PRT", source, repo, records_dir=tmp_path)


@pytest.mark.unit
@pytest.mark.parametrize(
    "record, old, new, pin",
    [
        ("isimip3b_v2_2015soc_manifest.json", "2" * 64, "4" * 64, "manifest_2015soc_pin"),
        ("isimip3b_registry.json", "3" * 64, "4" * 64, "hazard_registry_pin"),
        ("era5_registry.json", "b7fdfb012e6bcbc35647cfd3852a76c5922dfdf7ebfd1ca1a9219b39dd1294af", "4" * 64, "era5_gust_sha256"),
    ],
)
def test_a_decision_phase_refuses_any_other_record_that_is_not_the_pinned_one(tmp_path, config_copy, record, old, new, pin):
    repo = _repo(tmp_path, config_copy)
    _edit(tmp_path, record, old, new)
    with pytest.raises(prereg.PreregistrationError, match=pin):
        prereg.verify("PRT", _source(config_copy), repo, records_dir=tmp_path)


@pytest.mark.unit
def test_if_the_tag_prereg_v2_exists_in_this_repository_its_digest_is_the_live_one():
    """The tag is created after the design of M1 to M3; until then this test is skipped. After it, a change of the subset fails here (the CI fetches tags)."""
    source = _source(CONFIG)
    conflict = prereg.tag_conflict(prereg.registered_countries(source), source, REPO_ROOT, ignore_environment=True)
    if conflict is None:
        pytest.skip("the tag prereg-v2 does not exist yet")
    assert conflict == [], "the pre-registered subset differs from the tag prereg-v2: " + "; ".join(conflict)


@pytest.mark.unit
def test_the_digest_script_prints_the_message_and_creates_nothing(tmp_path, monkeypatch, capsys):
    before = subprocess.run(["git", "-C", str(REPO_ROOT), "tag", "-l", prereg.TAG_NAME], capture_output=True, text=True, check=True).stdout
    config_dir = Path(shutil.copytree(CONFIG, tmp_path / "config"))
    manifest = _pin_test_manifest(tmp_path, config_dir)
    script = _load_digest_script()
    monkeypatch.setattr(script, "verify_data", lambda countries: None)  # the content of the inputs is tested in test_input_integrity
    command_without_lock = ["--countries", "PRT", "--config-dir", str(config_dir), "--records-dir", str(tmp_path)]
    monkeypatch.setattr(prereg, "LOCK_FILE", "no-such.lock")
    unlocked = _run_script(script, command_without_lock, capsys)
    assert unlocked.returncode == 1 and "no environment lock file" in unlocked.stdout and "aggregate" not in unlocked.stdout
    monkeypatch.undo()
    monkeypatch.setattr(script, "verify_data", lambda countries: None)
    monkeypatch.setattr(prereg, "lock_differences", lambda tree: ["numpy: lock 1, installed 2"])
    other = _run_script(script, command_without_lock, capsys)
    assert other.returncode == 1 and "is not the one of" in other.stdout and "aggregate" not in other.stdout
    monkeypatch.setattr(prereg, "lock_differences", lambda tree: [])  # this test does not depend on the environment that runs it
    command = ["--countries", "PRT"]
    command += ["--config-dir", str(config_dir), "--records-dir", str(tmp_path)]
    done = _run_script(script, command, capsys)
    after = subprocess.run(["git", "-C", str(REPO_ROOT), "tag", "-l", prereg.TAG_NAME], capture_output=True, text=True, check=True).stdout
    assert done.returncode == 0 and f"prereg-v2\nsubset_version: {prereg.SUBSET_VERSION}\naggregate: " in done.stdout
    assert before == after
    manifest.write_text(json.dumps({"schema_version": 1, "entries": {}}), encoding="utf-8")
    refused = _run_script(script, command, capsys)
    assert refused.returncode == 1 and "not the pinned one" in refused.stdout and "aggregate:" not in refused.stdout



@pytest.mark.unit
def test_the_digest_script_prints_no_digest_when_an_input_differs(tmp_path, monkeypatch, capsys):
    config_dir = Path(shutil.copytree(CONFIG, tmp_path / "config"))
    _pin_test_manifest(tmp_path, config_dir)
    script = _load_digest_script()
    monkeypatch.setattr(prereg, "lock_differences", lambda tree: [])

    def differs(countries):
        raise input_integrity.InputGateError("PRT", ["raw/x.tif: expected a, found b (consumer: grid_alignment)"])

    monkeypatch.setattr(script, "verify_data", differs)
    done = _run_script(script, ["--countries", "PRT", "--config-dir", str(config_dir), "--records-dir", str(tmp_path)], capsys)
    assert done.returncode == 1 and "no digest" in done.stdout and "aggregate" not in done.stdout


def _load_digest_script():
    path = REPO_ROOT / "scripts" / "maintenance" / "preregistration_digest.py"
    spec = importlib.util.spec_from_file_location("preregistration_digest_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_script(script, argv, capsys):
    capsys.readouterr()
    code = script.main(argv)
    return subprocess.CompletedProcess(argv, code, capsys.readouterr().out, "")

# --- amendment of the registration (OQ-141): a new annotated tag, the registered tag is never moved ----------------------------------------------------


@pytest.mark.unit
def test_an_amendment_tag_becomes_the_registration_and_the_original_tag_is_left_as_it_was(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    assert prereg.resolve_tag_name(repo) == "prereg-v2"
    original = subprocess.run(["git", "-C", str(repo), "rev-parse", "refs/tags/prereg-v2"], capture_output=True, text=True, check=True).stdout
    _change_prt_subset_value(config_copy)
    assert prereg.tag_conflict(COUNTRIES, _source(config_copy), repo)  # the change is a deviation from the original tag
    with pytest.raises(prereg.PreregistrationError, match="differs from the tag prereg-v2"):
        prereg.verify("PRT", _source(config_copy), repo)
    _git(repo, "tag", "-a", "prereg-v2-a1", "-F", "-", stdin=prereg.tag_message(prereg.live_digests(COUNTRIES, _source(config_copy)), "prereg-v2-a1"))
    assert prereg.resolve_tag_name(repo) == "prereg-v2-a1"
    assert prereg.tag_conflict(COUNTRIES, _source(config_copy), repo) == []
    assert subprocess.run(["git", "-C", str(repo), "rev-parse", "refs/tags/prereg-v2"], capture_output=True, text=True, check=True).stdout == original


@pytest.mark.unit
def test_the_highest_amendment_wins_and_a_name_that_is_not_an_amendment_is_ignored(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    message = prereg.tag_message(prereg.live_digests(COUNTRIES, _source(config_copy)))
    for name in ("prereg-v2-a2", "prereg-v2-a10", "prereg-v2-a1", "prereg-v2-ax", "prereg-v2-a0", "prereg-v2-a01"):
        _git(repo, "tag", "-a", name, "-F", "-", stdin=message)
    assert prereg.resolve_tag_name(repo) == "prereg-v2-a10"


@pytest.mark.unit
def test_a_lightweight_amendment_tag_is_refused_because_it_carries_no_digest(tmp_path, config_copy):
    repo = _repo(tmp_path, config_copy)
    _git(repo, "tag", "prereg-v2-a1")
    with pytest.raises(prereg.PreregistrationError, match="lightweight"):
        prereg.verify("PRT", _source(config_copy), repo)
