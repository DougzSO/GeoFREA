"""The documentation sync tool (scripts/maintenance/doc_sync.py): detection, routing, decisions and the Stop/SessionStart hooks.

Every test runs on a temporary repository; the real repository, its data and the external execution folders are never read.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "maintenance" / "doc_sync.py"
spec = importlib.util.spec_from_file_location("doc_sync", SCRIPT)
ds = importlib.util.module_from_spec(spec)
sys.modules["doc_sync"] = ds
spec.loader.exec_module(ds)

REAL_MAP = json.loads((REPO / "docs" / "DOC_SYNC_MAP.json").read_text(encoding="utf-8"))
STATUS_TEXT = "# STATUS\n\nLast updated: test.\n"


def write(root: Path, rel: str, text: str = "x\n") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    shutil.copy(REPO / "docs" / "DOC_SYNC_MAP.json", root / "docs" / "DOC_SYNC_MAP.json")
    write(root, "docs/STATUS.md", STATUS_TEXT)
    for rule in REAL_MAP["rules"]:
        for doc in rule["docs"]:
            if not any(c in doc["path"] for c in "*{<") and not (root / doc["path"]).exists():
                write(root, doc["path"])
    write(root, "src/geofrea/siting_layers/a.py", "A = 1\n")
    write(root, "src/geofrea/core/c.py", "C = 1\n")
    write(root, "config/x.yaml", "k: 1\n")
    write(root, "docs/phases/F2b_siting_layers.md")
    assert ds.main(["--root", str(root), "init"]) == 0
    return root


def run(root, *argv):
    return ds.main(["--root", str(root), *argv])


def pending(root):
    return json.loads((root / ds.PENDING_REL).read_text(encoding="utf-8"))["items"]


def review_all(
    root, decision="NO_UPDATE_REQUIRED", justification="no content changed", evidence=""
):
    argv = ["review", "--path", "**", "--decision", decision, "--justification", justification]
    return run(root, *argv, *(["--evidence", evidence] if evidence else []))


def test_a_src_change_routes_to_its_phase_record_and_flags_methodology_as_conditional(repo, capsys):
    write(repo, "src/geofrea/siting_layers/a.py", "A = 2\n")
    assert run(repo, "impact") == 0
    item = pending(repo)["src/geofrea/siting_layers/a.py"]
    paths = [d["path"] for d in item["docs"]]
    assert item["class"] == "MAPPED" and item["change"] == "modified"
    assert paths[0] == "docs/phases/F2b_siting_layers.md" and "docs/METHODOLOGY.md" in paths
    assert "scientific effect" in item["docs"][1]["when"]
    assert "decision: UNDECIDED" in capsys.readouterr().out


def test_a_core_change_routes_to_architecture_documents(repo):
    write(repo, "src/geofrea/core/c.py", "C = 2\n")
    run(repo, "impact")
    paths = [d["path"] for d in pending(repo)["src/geofrea/core/c.py"]["docs"]]
    assert (
        "docs/phases/core.md" in paths
        and "docs/CONVENTIONS.md" in paths
        and "docs/PIPELINE_GUIDE.md" in paths
    )


def test_a_config_change_is_detected_and_routed(repo):
    write(repo, "config/x.yaml", "k: 2\n")
    run(repo, "impact")
    item = pending(repo)["config/x.yaml"]
    assert (
        "docs/OPEN_QUESTIONS.md" in [d["path"] for d in item["docs"]]
        and "configuration" in item["impact"]
    )


def test_added_and_removed_files_are_detected_and_unmapped_paths_need_review(repo):
    write(repo, "notes/new.txt")
    (repo / "config" / "x.yaml").unlink()
    run(repo, "impact")
    items = pending(repo)
    assert (
        items["notes/new.txt"]["change"] == "added"
        and items["notes/new.txt"]["class"] == "REVIEW_REQUIRED"
    )
    assert items["config/x.yaml"]["change"] == "removed" and items["config/x.yaml"]["sha"] is None


def test_binary_and_large_files_are_flagged_for_specific_review(repo):
    (repo / "notes").mkdir()
    (repo / "notes" / "b.bin").write_bytes(b"\0\1\2")
    write(repo, "notes/t.txt", "text\n")
    ctx = ds.Ctx(repo)
    ctx.cmap["large_file_bytes"] = 3
    changes, _ = ctx.changes()
    assert (
        ds.classify(repo, "notes/b.bin", changes["notes/b.bin"], ctx.cmap)["needs_specific_review"]
        == "binary file"
    )
    assert (
        ds.classify(repo, "notes/t.txt", changes["notes/t.txt"], ctx.cmap)["needs_specific_review"]
        == "large file"
    )


def test_changes_made_outside_the_edit_tools_are_found_by_the_stop_check(repo):
    subprocess.run(
        [sys.executable, "-c", f"open(r'{repo / 'config' / 'x.yaml'}', 'w').write('k: 99\\n')"],
        check=True,
    )
    out = ds.stop_decision(repo, False)
    assert out["decision"] == "block" and "1 unsynchronized change" in out["reason"]


def test_committing_a_synchronized_change_is_not_a_new_change(repo):
    if shutil.which("git") is None:
        pytest.skip("git not available")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.org"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    ds.main(["--root", str(repo), "init", "--force"])
    write(repo, "config/x.yaml", "k: 5\n")
    run(repo, "impact")
    assert review_all(repo) == 0 and run(repo, "finalize") == 0
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "c"], cwd=repo, check=True)
    assert ds.stop_decision(repo, False) is None
    write(repo, "config/x.yaml", "k: 6\n")
    assert ds.stop_decision(repo, False)["decision"] == "block"


def test_a_new_change_after_finalize_is_pending_again(repo):
    write(repo, "config/x.yaml", "k: 2\n")
    run(repo, "impact")
    review_all(repo)
    assert run(repo, "finalize") == 0 and ds.stop_decision(repo, False) is None
    write(repo, "config/x.yaml", "k: 3\n")
    assert ds.stop_decision(repo, False)["decision"] == "block"


def test_an_unaffected_document_can_be_recorded_as_no_update_but_needs_a_justification(repo):
    write(repo, "config/x.yaml", "k: 2\n")
    run(repo, "impact")
    with pytest.raises(SystemExit):
        run(
            repo,
            "review",
            "--path",
            "config/x.yaml",
            "--decision",
            "NO_UPDATE_REQUIRED",
            "--justification",
            " ",
        )
    assert run(repo, "validate") == 1
    review_all(repo, justification="comment-only change; no document content depends on it")
    assert run(repo, "validate") == 0


def test_a_decision_goes_stale_when_the_file_changes_again(repo):
    write(repo, "config/x.yaml", "k: 2\n")
    run(repo, "impact")
    review_all(repo)
    write(repo, "config/x.yaml", "k: 4\n")
    assert run(repo, "validate") == 1
    assert "decision" not in pending(repo)["config/x.yaml"]


def test_updated_requires_a_changed_candidate_document(repo):
    write(repo, "src/geofrea/siting_layers/a.py", "A = 2\n")
    run(repo, "impact")
    review_all(repo, decision="UPDATED", justification="phase record edited")
    assert run(repo, "validate") == 1
    write(repo, "docs/phases/F2b_siting_layers.md", "D-F2b-001 changed\n")
    run(repo, "impact")
    run(
        repo,
        "review",
        "--path",
        "src/**",
        "--decision",
        "UPDATED",
        "--justification",
        "phase record edited",
    )
    run(
        repo,
        "review",
        "--path",
        "docs/**",
        "--decision",
        "NO_UPDATE_REQUIRED",
        "--justification",
        "the edit itself",
    )
    assert run(repo, "validate") == 0


def test_owner_and_evidence_decisions_are_never_automatic_and_must_be_reflected_in_status_or_oq(
    repo,
):
    write(repo, "config/x.yaml", "k: 2\n")
    run(repo, "impact")
    review_all(
        repo, decision="OWNER_DECISION_REQUIRED", justification="value has no primary source"
    )
    assert run(repo, "validate") == 1
    review_all(
        repo,
        decision="OWNER_DECISION_REQUIRED",
        justification="value has no primary source",
        evidence="docs/OPEN_QUESTIONS.md OQ-999",
    )
    assert run(repo, "validate") == 0 and run(repo, "finalize") == 0
    state = json.loads((repo / ds.STATE_REL).read_text(encoding="utf-8"))
    assert state["carried_open"] == ["config/x.yaml"]
    with pytest.raises(SystemExit):
        run(repo, "review", "--path", "x", "--decision", "APPROVED", "--justification", "j")


def test_ignored_paths_secrets_and_state_files_are_not_read(repo, monkeypatch):
    for rel in (
        ".venv/lib/x.py",
        "__pycache__/a.pyc",
        "node_modules/p/i.js",
        ".env",
        ".env.local",
        "keys/service.pem",
        "keys/cdsapirc",
        ".session-lock",
        ".claude/settings.local.json",
        ".claude/doc-sync-events.jsonl",
    ):
        write(repo, rel)
    read = []
    real = ds.sha256_file
    monkeypatch.setattr(
        ds, "sha256_file", lambda p: read.append(Path(p).relative_to(repo).as_posix()) or real(p)
    )
    snap, _ = ds.Ctx(repo).current()
    assert not [
        r
        for r in read + list(snap)
        if r.startswith((".venv", "__pycache__", "node_modules", "keys/", ".env"))
        or r.endswith(("settings.local.json", "doc-sync-events.jsonl"))
    ]
    assert ".session-lock" not in snap and ds.STATE_REL not in snap and ds.PENDING_REL not in snap


def test_ingest_external_accepts_only_named_status_evidence_and_never_a_data_directory(
    repo, tmp_path
):
    ev = tmp_path / "ext"
    ev.mkdir()
    (ev / "preflight_308.md").write_text("preflight\n", encoding="utf-8")
    (ev / "PRT_0p1deg.ok").write_bytes(b"")
    (ev / "raw.tif").write_bytes(b"II*\0")
    data = tmp_path / "GeoFREA_data" / "x"
    data.mkdir(parents=True)
    (data / "a.csv").write_text("a\n", encoding="utf-8")
    assert (
        run(
            repo,
            "ingest-external",
            "--run-id",
            "308",
            "--file",
            str(ev / "preflight_308.md"),
            "--file",
            str(ev / "PRT_0p1deg.ok"),
        )
        == 0
    )
    manifest = json.loads(
        (repo / "docs/evidence/execution/308/ingested.json").read_text(encoding="utf-8")
    )
    assert {f["name"] for f in manifest["files"]} == {"preflight_308.md", "PRT_0p1deg.ok"}
    assert all(len(f["sha256"]) == 64 for f in manifest["files"]) and str(
        tmp_path
    ) not in json.dumps(manifest)
    for bad in (ev / "raw.tif", ev, data / "a.csv"):
        with pytest.raises(SystemExit):
            run(repo, "ingest-external", "--run-id", "308", "--file", str(bad))
    run(repo, "impact")
    assert "docs/evidence/execution/308/ingested.json" in pending(repo)


def test_stop_blocks_while_pending_then_releases_and_does_not_loop(repo):
    assert ds.stop_decision(repo, False) is None
    write(repo, "config/x.yaml", "k: 2\n")
    first = ds.stop_decision(repo, False)
    assert (
        first["decision"] == "block"
        and "doc_sync.py impact" in first["reason"]
        and "finalize" in first["reason"]
    )
    second = ds.stop_decision(repo, True)
    assert "decision" not in second and "still open" in second["systemMessage"]
    run(repo, "impact")
    review_all(repo)
    assert ds.stop_decision(repo, False)["decision"] == "block"  # decided but not finalized
    assert run(repo, "finalize") == 0
    assert ds.stop_decision(repo, False) is None


def test_the_real_stop_hook_process_blocks_and_releases_with_json_on_stdin(repo):
    cmd = [sys.executable, "-I", str(SCRIPT), "--root", str(repo), "stop-check"]
    clean = subprocess.run(
        cmd, input='{"stop_hook_active": false}', capture_output=True, text=True, check=False
    )
    assert clean.returncode == 0 and clean.stdout.strip() == ""
    write(repo, "config/x.yaml", "k: 2\n")
    blocked = subprocess.run(
        cmd, input='{"stop_hook_active": false}', capture_output=True, text=True, check=False
    )
    assert json.loads(blocked.stdout)["decision"] == "block"
    again = subprocess.run(
        cmd, input='{"stop_hook_active": true}', capture_output=True, text=True, check=False
    )
    assert "decision" not in json.loads(again.stdout)
    run(repo, "impact")
    review_all(repo)
    run(repo, "finalize")
    done = subprocess.run(cmd, input="{}", capture_output=True, text=True, check=False)
    assert done.stdout.strip() == ""


def test_session_start_loads_status_and_warns_about_pending_changes_and_a_lock(repo, capsys):
    write(repo, "config/x.yaml", "k: 2\n")
    write(repo, ".session-lock", "other session\n")
    assert run(repo, "session-start", "--hook") == 0
    payload = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    text = payload["additionalContext"]
    assert payload["hookEventName"] == "SessionStart"
    assert (
        "# STATUS" in text
        and "PENDING: 1 change" in text
        and "config/x.yaml" in text
        and ".session-lock present" in text
    )


def test_a_failing_script_is_never_a_completed_sync(repo, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk error")

    monkeypatch.setattr(ds, "Ctx", boom)
    blocked = ds.stop_decision(repo, False)
    assert blocked["decision"] == "block" and "not confirmed" in blocked["reason"]
    assert "NOT confirmed" in ds.stop_decision(repo, True)["systemMessage"]
    (repo / ds.MAP_REL).write_text("{bad json", encoding="utf-8")
    monkeypatch.undo()
    assert ds.stop_decision(repo, False)["decision"] == "block"


def test_validate_flags_a_retired_progress_file_and_a_missing_status(repo):
    write(repo, "docs/PROGRESS.json", "{}")
    assert run(repo, "validate") == 1
    (repo / "docs/PROGRESS.json").unlink()
    (repo / "docs/STATUS.md").unlink()
    run(repo, "impact")
    assert any(
        "STATUS.md is missing" in i
        for i in ds.problems_for(ds.Ctx(repo), ds.Ctx(repo).changes()[0], pending(repo))
    )


def test_glob_matching_follows_the_map_semantics():
    assert ds.matches("src/geofrea/core/a/b.py", ["src/geofrea/**"])
    assert ds.matches("main.py", ["main.py"]) and not ds.matches("sub/main.py", ["main.py"])
    assert ds.matches("docs/phases/F1.md", ["docs/phases/**"]) and not ds.matches(
        "docs/phases/x/y.md", ["docs/phases/*.md"]
    )


def test_the_map_covers_the_required_areas_and_points_to_existing_documents():
    patterns = {p for rule in REAL_MAP["rules"] for p in rule["patterns"]}
    for needed in (
        "src/geofrea/**",
        "main.py",
        "src/geofrea/core/**",
        "config/**",
        "tests/**",
        "scripts/maintenance/**",
        "docs/METHODOLOGY.md",
        "docs/DECISIONS.md",
        "docs/OPEN_QUESTIONS.md",
        "docs/LIMITATIONS.md",
        "docs/phases/**",
        "docs/evidence/**",
        "README.md",
        "docs/README.md",
    ):
        assert needed in patterns, needed
    for rule in REAL_MAP["rules"]:
        for doc in rule["docs"]:
            if not any(c in doc["path"] for c in "*{<"):
                assert (REPO / doc["path"]).exists(), doc["path"]


def test_finalize_reminds_about_the_memory_index_only_for_governance_changes(repo, capsys):
    write(repo, "CLAUDE.md", "rules\n")
    run(repo, "impact")
    review_all(repo)
    capsys.readouterr()
    assert run(repo, "finalize") == 0
    assert "memory index:" in capsys.readouterr().out
    write(repo, "config/x.yaml", "k: 9\n")
    run(repo, "impact")
    review_all(repo)
    capsys.readouterr()
    assert run(repo, "finalize") == 0
    assert "memory index:" not in capsys.readouterr().out
    assert not (repo / "memory").exists()
