"""Run F8 (`results_synthesis`) alone against the preserved official round, as a transaction (Session 9, owner decision of 2026-12-16, option B).

Every real invocation of `main.py` rewrites `outputs/official_round.json` at its start (`complete: false`) and at its end (incomplete, because only F8
ran). The finalizer of the round also keeps a copy of that declaration under `outputs/official/<invocation_id>/official_round.json`. This script:

1. checks the preserved declaration (complete, no problem, the three countries, official F7 products with the recorded SHA-256, and that the active
   declaration is byte for byte the preserved one);
2. keeps a second copy of the active declaration in the folder of the invocation (`official_round.active_before_f8.json`, never overwriting a file);
3. runs `main.py <ISO...> --phases results_synthesis --real-run` (only F8; F1 to F7 resume from their manifests);
4. in a `finally`, restores `outputs/official_round.json` from the preserved copy, also after a failure or an interrupt, and verifies bytes and SHA-256;
5. checks that no manifest entry of F1 to F7 changed (the entries and drawings of the presentation-only phases `potential_maps` and `lcoe_maps` are not
   part of that identity; their data artifacts are), writes the completion state of F8 apart, in `outputs/thesis/f8_completion.json`, and the register of
   the presentation products in `outputs/thesis/presentation_products.json`.

The F8 gate (`geofrea.results_synthesis.official_gate`) reads only the preserved declaration, so the temporary state of the active file does not matter to it.
Exit codes: 0 F8 ran and everything was verified; 1 preflight refused (nothing ran); 2 F8 failed (declaration restored); 3 the declaration could not be restored
or verified; 4 an F1 to F7 manifest entry changed.

    python scripts/audit/run_f8_official.py --plan-only     # the preflight and the command, nothing runs, nothing is written
    python scripts/audit/run_f8_official.py                 # the transaction
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROUND_FILE = "official_round.json"
BACKUP_NAME = "official_round.active_before_f8.json"
COMPLETION_NAME = "f8_completion.json"
COUNTRIES = ("PRT", "IND", "BRA")
F8_PHASE = "results_synthesis"
# Phases of the presentation partition (`core.code_fingerprint.PRESENTATION_PHASES`) whose manifest entry is not part of the scientific identity of the
# round: re-drawing them changes their code fingerprint, timestamps and PNGs, never a scientific result. Their data artifacts (the rasters that F8 and
# the presentation scripts read) stay in the snapshot, by content; only the entry and the images leave it.
PRESENTATION_ONLY_PHASES = ("potential_maps", "lcoe_maps")
IMAGE_SUFFIXES = (".png", ".pdf", ".svg", ".jpg", ".jpeg")
PRESENTATION_REGISTER_NAME = "presentation_products.json"

EXIT_OK, EXIT_REFUSED, EXIT_F8_FAILED, EXIT_NOT_RESTORED, EXIT_UPSTREAM_CHANGED = 0, 1, 2, 3, 4


class PreflightError(RuntimeError):
    """Nothing was run: the preserved declaration or the active copy is not what the transaction requires."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def latest_preserved(outputs: Path) -> Path:
    """The preserved declaration of the latest complete round (the rule of the gate)."""
    sys.path.insert(0, str(REPO / "src"))
    from geofrea.results_synthesis.official_gate import OfficialRoundError, preserved_declaration

    try:
        return preserved_declaration(outputs)
    except OfficialRoundError as exc:
        raise PreflightError(str(exc)) from exc


def preflight(outputs: Path, countries: Sequence[str] = COUNTRIES) -> tuple[Path, dict]:
    """Check the preserved declaration and its relation to the active one; return (path of the preserved copy, its content)."""
    preserved = latest_preserved(outputs)
    declaration = json.loads(preserved.read_text(encoding="utf-8"))
    if declaration.get("complete") is not True or declaration.get("problems"):
        raise PreflightError("the preserved declaration is not complete or lists problems")
    if sorted(declaration.get("countries", [])) != sorted(countries):
        raise PreflightError(f"the preserved declaration covers {declaration.get('countries')}, not {list(countries)}")
    missing = [
        name for name, expected in declaration.get("official_products", {}).items()
        if not (outputs / name).is_file() or sha256_file(outputs / name) != expected
    ]
    if missing:
        raise PreflightError(f"official F7 products missing or changed: {missing[:3]}")
    active = outputs / ROUND_FILE
    if not active.is_file() or active.read_bytes() != preserved.read_bytes():
        raise PreflightError("the active declaration is not byte for byte the preserved one: refusing to start (it could not be restored faithfully)")
    return preserved, declaration


def _artifact_rel(artifact: dict) -> str:
    path = artifact.get("path")
    return str(path.get("rel", "") if isinstance(path, dict) else path or "")


def _is_image(artifact: dict) -> bool:
    return _artifact_rel(artifact).lower().endswith(IMAGE_SUFFIXES)


def snapshot_upstream(outputs: Path, countries: Sequence[str]) -> dict[str, str]:
    """SHA-256 of the scientific identity of F1 to F7 by country.

    Every manifest entry and artifact of every phase except F8 and the presentation-only phases, in full. Of a presentation-only phase only the data
    artifacts (not the images) enter, each by its content hash: the entry (fingerprints, timestamps) and the drawings do not.
    """
    snapshot: dict[str, str] = {}
    for iso in countries:
        manifest = json.loads((outputs / iso / "manifest.json").read_text(encoding="utf-8"))
        skipped = {F8_PHASE, *PRESENTATION_ONLY_PHASES}
        phases = {name: entry for name, entry in manifest["phases"].items() if name not in skipped}
        artifacts = {k: v for k, v in manifest["artifacts"].items() if v.get("phase") not in skipped}
        data_of_drawing_phases = {
            k: v.get("content_sha256") or v.get("sha256")
            for k, v in manifest["artifacts"].items()
            if v.get("phase") in PRESENTATION_ONLY_PHASES and not _is_image(v)
        }
        blob = json.dumps({"phases": phases, "artifacts": artifacts, "data_of_drawing_phases": data_of_drawing_phases}, sort_keys=True).encode("utf-8")
        snapshot[iso] = hashlib.sha256(blob).hexdigest()
    return snapshot


def presentation_register(outputs: Path, countries: Sequence[str]) -> dict:
    """The products of the presentation-only phases, kept apart from the scientific identity: path, SHA-256, the data they were drawn from, the code."""
    register: dict = {
        "status": "presentation-derived; not part of the scientific identity of the official round",
        "phases": list(PRESENTATION_ONLY_PHASES),
        "countries": {},
    }
    for iso in countries:
        manifest = json.loads((outputs / iso / "manifest.json").read_text(encoding="utf-8"))
        per_phase = {}
        for name in PRESENTATION_ONLY_PHASES:
            entry = manifest["phases"].get(name)
            if entry is None:
                continue
            owned = {k: v for k, v in manifest["artifacts"].items() if v.get("phase") == name}
            per_phase[name] = {
                "code_fingerprint": entry.get("code_fingerprint"),
                "config_fingerprint": entry.get("config_fingerprint"),
                "methodology_version": entry.get("methodology_version"),
                "finished_at": entry.get("finished_at"),
                "rendering_parameters": {k: v for k, v in (entry.get("output") or {}).items() if k in ("figures_mode", "country_code")},
                "sources": dict(sorted((entry.get("consumed_run_ids") or {}).items())),
                "products": {
                    k: {"path": _artifact_rel(v), "sha256": v.get("sha256"), "size_bytes": v.get("size_bytes")}
                    for k, v in sorted(owned.items()) if _is_image(v)
                },
                "data": {
                    k: {"path": _artifact_rel(v), "sha256": v.get("sha256"), "content_sha256": v.get("content_sha256")}
                    for k, v in sorted(owned.items()) if not _is_image(v)
                },
            }
        register["countries"][iso] = per_phase
    return register


def _restore(preserved: Path, active: Path) -> tuple[bool, str]:
    """Copy the preserved declaration over the active one (through a temporary file) and verify bytes and SHA-256."""
    try:
        temporary = active.with_name(active.name + ".restoring")
        shutil.copyfile(preserved, temporary)
        os.replace(temporary, active)
        same = active.read_bytes() == preserved.read_bytes() and sha256_file(active) == sha256_file(preserved)
        return same, "" if same else "bytes differ after the restoration"
    except OSError as exc:
        return False, str(exc)


def default_launcher(command: Sequence[str]) -> int:
    return subprocess.run(list(command), cwd=REPO, check=False).returncode


def run_transaction(
    outputs: Path,
    thesis_dir: Path,
    command: Sequence[str],
    *,
    countries: Sequence[str] = COUNTRIES,
    launcher: Callable[[Sequence[str]], int] = default_launcher,
) -> int:
    """Run `command` (F8 alone) as the transaction described in the module docstring; return the exit code."""
    outputs = Path(outputs)
    try:
        preserved, declaration = preflight(outputs, countries)
    except PreflightError as exc:
        print(f"REFUSED: {exc}")
        return EXIT_REFUSED
    active = outputs / ROUND_FILE
    backup = preserved.parent / BACKUP_NAME
    original = sha256_file(preserved)
    if backup.exists():
        if sha256_file(backup) != original:
            print(f"REFUSED: {backup.name} already exists and differs from the active declaration; it is never overwritten")
            return EXIT_REFUSED
    else:
        shutil.copyfile(active, backup)
        if backup.read_bytes() != active.read_bytes() or sha256_file(backup) != original:
            print("REFUSED: the copy of the active declaration is not identical")
            return EXIT_REFUSED
    before = snapshot_upstream(outputs, countries)
    code, error = None, ""
    try:
        code = launcher(command)
    except BaseException as exc:  # noqa: BLE001 - an interrupt must still restore the declaration
        error = f"{type(exc).__name__}: {exc}"
    finally:
        restored, why = _restore(preserved, active)
    if not restored:
        print(f"NOT RESTORED: {why}. Copy {preserved} over {active} by hand and compare SHA-256 {original}.")
        return EXIT_NOT_RESTORED
    after = snapshot_upstream(outputs, countries)
    changed = sorted(iso for iso in countries if before[iso] != after[iso])
    thesis_dir = Path(thesis_dir)
    thesis_dir.mkdir(parents=True, exist_ok=True)
    manifests = {iso: json.loads((outputs / iso / "manifest.json").read_text(encoding="utf-8")) for iso in countries}
    record = {
        "invocation_id_of_the_round": declaration["invocation_id"],
        "round_declaration_sha256": original,
        "active_declaration_restored_and_verified": True,
        "command": [Path(c).name if c == sys.executable else c for c in command],
        "exit_code_of_main": code,
        "error": error,
        "f1_to_f7_manifest_entries_unchanged": not changed,
        "f1_to_f7_changed_for": changed,
        "results_synthesis": {
            iso: {k: manifests[iso]["phases"].get(F8_PHASE, {}).get(k) for k in ("status", "started_at", "finished_at", "methodology_version", "code_fingerprint")}
            for iso in countries
        },
    }
    (thesis_dir / PRESENTATION_REGISTER_NAME).write_text(
        json.dumps(presentation_register(outputs, countries), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (thesis_dir / COMPLETION_NAME).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if changed:
        print(f"UPSTREAM CHANGED: the manifest entries of F1 to F7 changed for {changed}")
        return EXIT_UPSTREAM_CHANGED
    if code != 0:
        print(f"F8 FAILED (exit {code}{', ' + error if error else ''}); the declaration was restored and verified")
        return EXIT_F8_FAILED
    print("F8 done; the declaration was restored and verified; F1 to F7 manifest entries unchanged")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan-only", action="store_true", help="run the preflight and print the command; run nothing and write nothing")
    parser.add_argument("--countries", nargs="+", default=list(COUNTRIES))
    args = parser.parse_args(argv)
    sys.path.insert(0, str(REPO / "src"))
    from geofrea.core import paths as core_paths

    outputs = core_paths.outputs_dir()
    command = [sys.executable, str(REPO / "main.py"), *args.countries, "--phases", F8_PHASE, "--real-run"]
    if args.plan_only:
        try:
            preserved, declaration = preflight(outputs, args.countries)
        except PreflightError as exc:
            print(f"REFUSED: {exc}")
            return EXIT_REFUSED
        print(f"preflight passed: {preserved} (invocation {declaration['invocation_id']}, sha256 {sha256_file(preserved)})")
        print("command:", " ".join(command))
        return EXIT_OK
    return run_transaction(outputs, core_paths.thesis_dir(), command, countries=args.countries)


if __name__ == "__main__":
    sys.exit(main())
