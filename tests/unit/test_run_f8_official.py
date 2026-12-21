"""The transaction that runs F8 alone against the preserved official round (Session 9, option B)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("run_f8_official", REPO / "scripts" / "audit" / "run_f8_official.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

COUNTRIES = ("AAA", "BBB")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _outputs(tmp_path: Path) -> Path:
    outputs = tmp_path / "outputs"
    folder = outputs / "official" / "inv1"
    products = {}
    for iso in COUNTRIES:
        product = folder / iso / "climate_evaluation" / f"f7_catalog_{iso}.parquet"
        product.parent.mkdir(parents=True)
        product.write_bytes(f"official f7 {iso}".encode())
        products[product.relative_to(outputs).as_posix()] = _sha(product.read_bytes())
        manifest = outputs / iso / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            json.dumps(
                {
                    "phases": {
                        "lcoe_modeling": {"status": "success", "finished_at": "t1"},
                        "results_synthesis": {"status": "stale_upstream", "finished_at": "old"},
                    },
                    "artifacts": {"lcoe": {"phase": "lcoe_modeling", "sha256": "a"}},
                }
            ),
            encoding="utf-8",
        )
    declaration = {
        "complete": True,
        "problems": [],
        "countries": list(COUNTRIES),
        "invocation_id": "inv1",
        "official_products": products,
    }
    text = json.dumps(declaration, indent=2, sort_keys=True) + "\n"
    (folder / "official_round.json").write_text(text, encoding="utf-8")
    (outputs / "official_round.json").write_text(text, encoding="utf-8")
    return outputs


def _run(outputs: Path, tmp_path: Path, launcher):
    return tool.run_transaction(outputs, tmp_path / "thesis", ["main.py"], countries=COUNTRIES, launcher=launcher)


def _clobber(outputs: Path) -> None:
    """What an invocation of main.py does to the active declaration."""
    (outputs / "official_round.json").write_text(json.dumps({"complete": False, "problems": ["an invocation started"]}), encoding="utf-8")


def _preserved_bytes(outputs: Path) -> bytes:
    return (outputs / "official" / "inv1" / "official_round.json").read_bytes()


def test_a_successful_run_restores_the_declaration_and_records_f8_apart(tmp_path):
    outputs = _outputs(tmp_path)
    original = _preserved_bytes(outputs)

    def launcher(command):
        _clobber(outputs)
        for iso in COUNTRIES:  # F8 writes its own manifest entry only
            path = outputs / iso / "manifest.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["phases"]["results_synthesis"] = {"status": "success", "finished_at": "new"}
            path.write_text(json.dumps(data), encoding="utf-8")
        return 0

    assert _run(outputs, tmp_path, launcher) == tool.EXIT_OK
    assert (outputs / "official_round.json").read_bytes() == original
    assert (outputs / "official" / "inv1" / tool.BACKUP_NAME).read_bytes() == original
    record = json.loads((tmp_path / "thesis" / tool.COMPLETION_NAME).read_text(encoding="utf-8"))
    assert record["f1_to_f7_manifest_entries_unchanged"] is True
    assert record["active_declaration_restored_and_verified"] is True
    assert record["round_declaration_sha256"] == _sha(original)
    assert record["results_synthesis"]["AAA"]["status"] == "success"


def test_a_failure_of_f8_leaves_the_original_declaration_in_place(tmp_path):
    outputs = _outputs(tmp_path)
    original = _preserved_bytes(outputs)

    def launcher(command):
        _clobber(outputs)
        return 1

    assert _run(outputs, tmp_path, launcher) == tool.EXIT_F8_FAILED
    assert (outputs / "official_round.json").read_bytes() == original


@pytest.mark.parametrize("exception", [KeyboardInterrupt, RuntimeError("boom")])
def test_an_interrupt_or_an_exception_during_the_run_still_restores_the_declaration(tmp_path, exception):
    outputs = _outputs(tmp_path)
    original = _preserved_bytes(outputs)

    def launcher(command):
        _clobber(outputs)
        raise exception

    assert _run(outputs, tmp_path, launcher) == tool.EXIT_F8_FAILED
    assert (outputs / "official_round.json").read_bytes() == original
    assert json.loads((tmp_path / "thesis" / tool.COMPLETION_NAME).read_text(encoding="utf-8"))["error"]


def test_an_incomplete_preserved_declaration_refuses_before_anything_runs(tmp_path):
    outputs = _outputs(tmp_path)
    preserved = outputs / "official" / "inv1" / "official_round.json"
    data = json.loads(preserved.read_text(encoding="utf-8"))
    data["complete"] = False
    preserved.write_text(json.dumps(data), encoding="utf-8")
    called = []
    assert _run(outputs, tmp_path, lambda c: called.append(c) or 0) == tool.EXIT_REFUSED
    assert called == []


def test_an_official_product_with_a_different_hash_refuses_before_anything_runs(tmp_path):
    outputs = _outputs(tmp_path)
    next((outputs / "official").rglob("*.parquet")).write_bytes(b"edited")
    called = []
    assert _run(outputs, tmp_path, lambda c: called.append(c) or 0) == tool.EXIT_REFUSED
    assert called == []


def test_an_active_declaration_that_is_not_the_preserved_one_refuses_and_is_left_alone(tmp_path):
    outputs = _outputs(tmp_path)
    _clobber(outputs)
    clobbered = (outputs / "official_round.json").read_bytes()
    called = []
    assert _run(outputs, tmp_path, lambda c: called.append(c) or 0) == tool.EXIT_REFUSED
    assert called == [] and (outputs / "official_round.json").read_bytes() == clobbered


def test_an_existing_backup_that_differs_is_never_overwritten(tmp_path):
    outputs = _outputs(tmp_path)
    backup = outputs / "official" / "inv1" / tool.BACKUP_NAME
    backup.write_text("something else", encoding="utf-8")
    called = []
    assert _run(outputs, tmp_path, lambda c: called.append(c) or 0) == tool.EXIT_REFUSED
    assert called == [] and backup.read_text(encoding="utf-8") == "something else"


def test_a_change_in_an_f1_to_f7_manifest_entry_is_reported_and_the_declaration_is_still_restored(tmp_path):
    outputs = _outputs(tmp_path)
    original = _preserved_bytes(outputs)

    def launcher(command):
        _clobber(outputs)
        path = outputs / "AAA" / "manifest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["phases"]["lcoe_modeling"]["finished_at"] = "rerun"  # an upstream phase executed again
        path.write_text(json.dumps(data), encoding="utf-8")
        return 0

    assert _run(outputs, tmp_path, launcher) == tool.EXIT_UPSTREAM_CHANGED
    assert (outputs / "official_round.json").read_bytes() == original
    record = json.loads((tmp_path / "thesis" / tool.COMPLETION_NAME).read_text(encoding="utf-8"))
    assert record["f1_to_f7_changed_for"] == ["AAA"]


def test_a_restoration_that_cannot_be_verified_is_reported_loudly(tmp_path, monkeypatch):
    outputs = _outputs(tmp_path)
    monkeypatch.setattr(tool, "_restore", lambda preserved, active: (False, "disk full"))
    assert _run(outputs, tmp_path, lambda c: 0) == tool.EXIT_NOT_RESTORED


def test_the_command_runs_f8_alone_on_a_real_run():
    source = (REPO / "scripts" / "audit" / "run_f8_official.py").read_text(encoding="utf-8")
    assert '"--phases", F8_PHASE, "--real-run"' in source and 'F8_PHASE = "results_synthesis"' in source
    assert "--rerun" not in source.split("def main")[1]


def _with_drawing_phases(outputs: Path) -> None:
    for iso in COUNTRIES:
        path = outputs / iso / "manifest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["phases"]["lcoe_maps"] = {"status": "success", "finished_at": "t0", "code_fingerprint": "c0", "config_fingerprint": "g0", "output": {"figures_mode": "all"}}
        data["artifacts"]["lcoe_nominal_x"] = {"phase": "lcoe_maps", "path": {"rel": "outputs/x.tif"}, "sha256": "f0", "content_sha256": "tif:1", "mtime_ns": 1}
        data["artifacts"]["fig_x"] = {"phase": "lcoe_maps", "path": {"rel": "outputs/x.png"}, "sha256": "p0", "size_bytes": 3, "mtime_ns": 1}
        path.write_text(json.dumps(data), encoding="utf-8")


def _edit(outputs: Path, edit) -> None:
    path = outputs / "AAA" / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def _snapshot_after(tmp_path: Path, edit) -> tuple[dict, dict]:
    outputs = _outputs(tmp_path)
    _with_drawing_phases(outputs)
    before = tool.snapshot_upstream(outputs, COUNTRIES)
    _edit(outputs, edit)
    return before, tool.snapshot_upstream(outputs, COUNTRIES)


def test_redrawing_a_presentation_only_phase_does_not_change_the_scientific_snapshot(tmp_path):
    def redraw(data):
        data["phases"]["lcoe_maps"].update(finished_at="t9", code_fingerprint="c9")
        data["artifacts"]["fig_x"].update(sha256="p9", mtime_ns=9)
        data["artifacts"]["lcoe_nominal_x"].update(sha256="f9", mtime_ns=9)  # same pixels, other bytes and mtime

    before, after = _snapshot_after(tmp_path, redraw)
    assert before == after


def test_a_change_in_a_raster_of_a_presentation_only_phase_is_still_detected(tmp_path):
    before, after = _snapshot_after(tmp_path, lambda d: d["artifacts"]["lcoe_nominal_x"].update(content_sha256="tif:2"))
    assert before["AAA"] != after["AAA"] and before["BBB"] == after["BBB"]


def test_a_change_in_a_scientific_phase_is_still_detected(tmp_path):
    before, after = _snapshot_after(tmp_path, lambda d: d["phases"]["lcoe_modeling"].update(code_fingerprint="new"))
    assert before["AAA"] != after["AAA"]
    before, after = _snapshot_after(tmp_path / "b", lambda d: d["artifacts"]["lcoe"].update(sha256="b"))
    assert before["AAA"] != after["AAA"]


def test_the_phases_left_out_are_drawing_phases_of_the_presentation_partition():
    from geofrea.core import code_fingerprint as codefp

    assert set(tool.PRESENTATION_ONLY_PHASES) <= set(codefp.PRESENTATION_PHASES)
    assert tool.F8_PHASE not in tool.PRESENTATION_ONLY_PHASES


def test_the_presentation_products_are_registered_with_hashes_sources_and_code(tmp_path):
    outputs = _outputs(tmp_path)
    _with_drawing_phases(outputs)
    register = tool.presentation_register(outputs, COUNTRIES)
    entry = register["countries"]["AAA"]["lcoe_maps"]
    assert entry["products"]["fig_x"]["sha256"] == "p0" and entry["data"]["lcoe_nominal_x"]["content_sha256"] == "tif:1"
    assert entry["code_fingerprint"] == "c0" and entry["rendering_parameters"] == {"figures_mode": "all"}
    assert "presentation-derived" in register["status"]


def test_a_run_writes_the_register_of_the_presentation_products(tmp_path):
    outputs = _outputs(tmp_path)
    _with_drawing_phases(outputs)
    assert _run(outputs, tmp_path, lambda c: 0) == tool.EXIT_OK
    written = json.loads((tmp_path / "thesis" / tool.PRESENTATION_REGISTER_NAME).read_text(encoding="utf-8"))
    assert set(written["countries"]) == set(COUNTRIES)
