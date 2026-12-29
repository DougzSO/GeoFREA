"""The publication gate of F8 (M-F7-13, DEC-154): an official publication needs a complete, unchanged official round."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from geofrea.results_synthesis import official_gate
from geofrea.results_synthesis.official_gate import (
    OfficialRoundError,
    not_official_provenance,
    verify_official_round,
)

ISO = "AAA"
VERSION = "12.2.0"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _round(tmp_path: Path, **override) -> tuple[Path, Path]:
    outputs = tmp_path / "outputs"
    product = outputs / "official" / "inv1" / ISO / "climate_evaluation" / "f7_catalog_AAA.parquet"
    product.parent.mkdir(parents=True)
    product.write_bytes(b"official f7")
    manifest = outputs / ISO / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"phases": {"climate_evaluation": {"status": "success", "finished_at": "2026-12-15T20:16:35+00:00"}}}),
        encoding="utf-8",
    )
    declaration = {
        "complete": True,
        "problems": [],
        "dirty": False,
        "countries": [ISO],
        "invocation_id": "inv1",
        "run_id": "r1",
        "git_commit": "abc",
        "methodology_version": VERSION,
        "official_products": {"official/inv1/AAA/climate_evaluation/f7_catalog_AAA.parquet": _sha(b"official f7")},
        "execution": {ISO: {"climate_evaluation": {"finished_at": "2026-12-15T20:16:35+00:00"}}},
    }
    declaration.update(override)
    preserved = outputs / "official" / "inv1" / "official_round.json"
    preserved.write_text(json.dumps(declaration), encoding="utf-8")
    # the active declaration is what an invocation of main.py leaves while it runs: never read by the gate
    (outputs / "official_round.json").write_text(json.dumps({"complete": False, "problems": ["an invocation started"]}), encoding="utf-8")
    return outputs, manifest


def _verify(outputs: Path, manifest: Path, version: str = VERSION):
    return verify_official_round(outputs, ISO, manifest, methodology_version=version)


def test_a_complete_round_is_accepted_and_cited(tmp_path):
    outputs, manifest = _round(tmp_path)
    cited = _verify(outputs, manifest).provenance()
    assert cited["official"] is True
    assert cited["invocation_id"] == "inv1"
    assert list(cited["f7_official_products"].values()) == [_sha(b"official f7")]


def test_a_build_that_is_not_official_says_so():
    assert not_official_provenance() == {"official": False}


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"problems": ["x"]}, "lists problems"),
        ({"dirty": True}, "not clean"),
        ({"countries": ["BBB"]}, "not a country of the round"),
        ({"methodology_version": "12.0.0"}, "methodology"),
    ],
)
def test_the_gate_refuses_an_incomplete_or_mismatched_declaration(tmp_path, override, reason):
    outputs, manifest = _round(tmp_path, **override)
    with pytest.raises(OfficialRoundError, match=reason):
        _verify(outputs, manifest)


def test_the_gate_refuses_an_incomplete_preserved_declaration(tmp_path):
    outputs, manifest = _round(tmp_path, complete=False)
    with pytest.raises(OfficialRoundError, match="no complete preserved declaration"):
        _verify(outputs, manifest)


def test_the_gate_reads_the_preserved_declaration_and_ignores_the_active_one(tmp_path):
    outputs, manifest = _round(tmp_path)
    assert json.loads((outputs / "official_round.json").read_text(encoding="utf-8"))["complete"] is False
    assert _verify(outputs, manifest).invocation_id == "inv1"
    (outputs / "official_round.json").unlink()
    assert _verify(outputs, manifest).invocation_id == "inv1"


def test_the_gate_refuses_without_any_preserved_declaration(tmp_path):
    (tmp_path / "official_round.json").write_text(json.dumps({"complete": True, "problems": []}), encoding="utf-8")
    with pytest.raises(OfficialRoundError, match="no complete preserved declaration"):
        _verify(tmp_path, tmp_path / "manifest.json")


def test_the_gate_refuses_a_declaration_that_is_not_in_the_folder_of_its_invocation(tmp_path):
    outputs, manifest = _round(tmp_path)
    shutil.move(str(outputs / "official" / "inv1"), str(outputs / "official" / "other"))
    with pytest.raises(OfficialRoundError, match="no complete preserved declaration"):
        _verify(outputs, manifest)


def test_the_latest_complete_round_is_the_one_cited(tmp_path):
    outputs, manifest = _round(tmp_path)
    older = outputs / "official" / "inv0"
    older.mkdir()
    (older / "official_round.json").write_text(json.dumps({"complete": True, "invocation_id": "inv0"}), encoding="utf-8")
    assert _verify(outputs, manifest).invocation_id == "inv1"


def test_the_gate_refuses_an_official_product_that_changed_or_vanished(tmp_path):
    outputs, manifest = _round(tmp_path)
    product = next((outputs / "official").rglob("*.parquet"))
    product.write_bytes(b"edited after the round")
    with pytest.raises(OfficialRoundError, match="changed after the round"):
        _verify(outputs, manifest)
    product.unlink()
    with pytest.raises(OfficialRoundError, match="missing"):
        _verify(outputs, manifest)


def test_the_gate_refuses_a_phase_that_ran_again_after_the_round(tmp_path):
    outputs, manifest = _round(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["phases"]["climate_evaluation"]["finished_at"] = "2026-12-17T00:00:00+00:00"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(OfficialRoundError, match="ran again after the round"):
        _verify(outputs, manifest)


def test_the_gate_refuses_a_phase_that_is_no_longer_a_success(tmp_path):
    outputs, manifest = _round(tmp_path)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["phases"]["climate_evaluation"]["status"] = "stale_upstream"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(OfficialRoundError, match="not success"):
        _verify(outputs, manifest)


def test_the_gate_refuses_a_country_with_no_official_f7_product(tmp_path):
    outputs, manifest = _round(tmp_path, official_products={})
    with pytest.raises(OfficialRoundError, match="no official F7 product"):
        _verify(outputs, manifest)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *args], check=True, capture_output=True)


def test_the_gate_checks_the_registration_tag_against_the_commit_of_the_round(tmp_path):
    outputs, manifest = _round(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("a", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "tagged")
    aggregate = "e" * 64
    _git(repo, "tag", "-a", "prereg-v2", "-m", f"subset_version: 7\naggregate: {aggregate}")
    (repo / "b.txt").write_text("b", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "round")
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    declaration = outputs / "official" / "inv1" / "official_round.json"
    data = json.loads(declaration.read_text(encoding="utf-8"))
    data["git_commit"] = commit
    declaration.write_text(json.dumps(data), encoding="utf-8")
    cited = verify_official_round(outputs, ISO, manifest, methodology_version=VERSION, repo=repo).provenance()
    assert cited["preregistration_tag"] == "prereg-v2" and cited["preregistration_aggregate"] == aggregate
    data["git_commit"] = "0" * 40  # a round commit the tag is not an ancestor of
    declaration.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(OfficialRoundError, match="not an ancestor"):
        verify_official_round(outputs, ISO, manifest, methodology_version=VERSION, repo=repo)
    _git(repo, "tag", "-d", "prereg-v2")
    _git(repo, "tag", "prereg-v2")  # lightweight
    with pytest.raises(OfficialRoundError, match="lightweight"):
        verify_official_round(outputs, ISO, manifest, methodology_version=VERSION, repo=repo)


def test_the_gate_refuses_a_provisional_f7_product_outside_the_official_folder(tmp_path):
    outputs, manifest = _round(tmp_path)
    provisional = outputs / ISO / "climate_evaluation" / "f7_catalog_AAA.parquet"
    provisional.parent.mkdir(parents=True)
    provisional.write_bytes(b"provisional f7")
    declaration = outputs / "official" / "inv1" / "official_round.json"
    data = json.loads(declaration.read_text(encoding="utf-8"))
    data["official_products"][f"{ISO}/climate_evaluation/f7_catalog_AAA.parquet"] = _sha(b"provisional f7")
    declaration.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(OfficialRoundError, match="outside the folder of its invocation"):
        _verify(outputs, manifest)


BASE = "| Version | 12.2.0 |\n\n- **RQ5.** five.\n\n| 12.2.0 | d | c |\n"
ADDED = "| Version | 12.3.0 |\n\n- **RQ5.** five.\n- **RQ-T (exploratory).** q\n  - sub\n\n| 12.3.0 | d | rqt |\n| 12.2.0 | d | c |\n"


def _exception(tmp_path, monkeypatch, *, text=ADDED, decisions="## DEC-163 - RQ-T\n", tag="prereg-v2-a3", digest="d" * 64,
               **pins):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "docs" / "METHODOLOGY.md").write_text(BASE, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "round")
    _git(repo, "tag", "-a", tag, "-m", f"{tag}\nsubset_version: 7\naggregate: {digest}")
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    outputs, manifest = _round(tmp_path, git_commit=commit)
    (repo / "docs" / "METHODOLOGY.md").write_text(text, encoding="utf-8")
    (repo / "docs" / "DECISIONS.md").write_text(decisions, encoding="utf-8")
    preserved = outputs / "official" / "inv1" / "official_round.json"
    values = {"invocation_id": "inv1", "declaration_sha256": _sha(preserved.read_bytes()),
              "preregistration_aggregate": "d" * 64, **pins}
    monkeypatch.setattr(official_gate, "AUTHORIZED_EXCEPTION", replace(official_gate.AUTHORIZED_EXCEPTION, **values))
    return lambda version="12.3.0": verify_official_round(outputs, ISO, manifest, methodology_version=version, repo=repo)


def test_the_authorized_pair_is_accepted_and_recorded(tmp_path, monkeypatch):
    cited = _exception(tmp_path, monkeypatch)().provenance()
    assert cited["methodology_version_exception"] == "DEC-163"
    assert cited["round_methodology_version"] == "12.2.0"


@pytest.mark.parametrize(
    ("setup", "version", "reason"),
    [
        ({}, "12.4.0", "this build reads 12.4.0"),
        ({"decisions": "## DEC-162 - other\n"}, "12.3.0", "DEC-163 is not recorded"),
        ({"tag": "prereg-v2-a4"}, "12.3.0", "needs the tag prereg-v2-a3"),
        ({"digest": "e" * 64}, "12.3.0", "not the registered one"),
        ({"invocation_id": "inv2"}, "12.3.0", "covers only the preserved declaration"),
        ({"declaration_sha256": "0" * 64}, "12.3.0", "covers only the preserved declaration"),
        ({"text": ADDED.replace("five", "changed")}, "12.3.0", "differs from the text of the round"),
        ({"text": ADDED + "- **an extra methodology item.** new\n"}, "12.3.0", "differs from the text of the round"),
    ],
)
def test_the_exception_refuses_everything_else(tmp_path, monkeypatch, setup, version, reason):
    verify = _exception(tmp_path, monkeypatch, **setup)
    with pytest.raises(OfficialRoundError, match=reason):
        verify(version)


def test_the_exception_does_not_weaken_the_other_checks(tmp_path, monkeypatch):
    verify = _exception(tmp_path, monkeypatch)
    product = tmp_path / "outputs" / "official" / "inv1" / ISO / "climate_evaluation" / "f7_catalog_AAA.parquet"
    product.write_bytes(b"changed")
    with pytest.raises(OfficialRoundError, match="changed after the round"):
        verify()


def test_the_exception_needs_the_repository(tmp_path):
    outputs, manifest = _round(tmp_path)
    with pytest.raises(OfficialRoundError, match="needs the repository"):
        _verify(outputs, manifest, "12.3.0")


def test_an_amendment_registered_after_the_round_does_not_replace_the_tag_in_force(tmp_path):
    outputs, manifest = _round(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")

    def commit_and_tag(name: str, digest: str | None) -> str:
        (repo / f"{name}.txt").write_text(name, encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", name)
        if digest:
            _git(repo, "tag", "-a", name, "-m", f"subset_version: 7\naggregate: {digest}")
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    commit_and_tag("prereg-v2-a3", "c" * 64)
    round_commit = commit_and_tag("round", None)
    later_commit = commit_and_tag("prereg-v2-a4", "d" * 64)
    declaration = outputs / "official" / "inv1" / "official_round.json"
    data = json.loads(declaration.read_text(encoding="utf-8"))
    for commit, tag in ((round_commit, "prereg-v2-a3"), (later_commit, "prereg-v2-a4")):
        data["git_commit"] = commit
        declaration.write_text(json.dumps(data), encoding="utf-8")
        cited = verify_official_round(outputs, ISO, manifest, methodology_version=VERSION, repo=repo)
        assert cited.preregistration_tag == tag
