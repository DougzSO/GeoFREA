"""Documentation sync: detect repository changes, route them to the documents they may affect, and gate the end of a task.

Python standard library only. The semantic decision (does a document need an edit?) is taken by the
Claude Code session from the routing map `docs/DOC_SYNC_MAP.json`; this tool never writes document content.

Commands: init, session-start, impact, report, review, validate, finalize, ingest-external, stop-check.
Policy and workflow: `docs/DOC_SYNC_POLICY.md`.

Local state (untracked, in `.claude/`): `doc-sync-state.json` (baseline fingerprints) and
`doc-sync-pending.json` (the decision for each changed file of the open cycle). Snapshots are SHA-256 of the
file contents (streamed), so a commit of an already synchronized change is not a new change.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MAP_REL = "docs/DOC_SYNC_MAP.json"
STATE_REL = ".claude/doc-sync-state.json"
PENDING_REL = ".claude/doc-sync-pending.json"
DECISIONS = ("UPDATED", "NO_UPDATE_REQUIRED", "OWNER_DECISION_REQUIRED", "EVIDENCE_PENDING")
OPEN_DECISIONS = ("OWNER_DECISION_REQUIRED", "EVIDENCE_PENDING")
# Paths whose change may alter the continuity index kept outside the repository (non-blocking reminder at finalize).
CONTINUITY_PATHS = (
    "CLAUDE.md",
    "docs/CONVENTIONS.md",
    "docs/README.md",
    "docs/DOC_SYNC_POLICY.md",
    "docs/DOC_SYNC_MAP.json",
    "scripts/maintenance/",
    ".claude/settings",
)


def touches_continuity(paths) -> bool:
    return any(str(p).startswith(CONTINUITY_PATHS) for p in paths)


OPEN_DECISION_DOCS = ("docs/STATUS.md", "docs/OPEN_QUESTIONS.md")
BINARY_EXT = {
    ".npz",
    ".npy",
    ".parquet",
    ".tif",
    ".tiff",
    ".nc",
    ".png",
    ".jpg",
    ".jpeg",
    ".pdf",
    ".zip",
    ".gz",
    ".pkl",
    ".gpkg",
    ".shp",
    ".xlsx",
}
SECRET_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*credentials*",
    "*cdsapirc*",
    "*netrc*",
    "*.token",
    "*secret*",
)
DEFAULT_EXCLUDE_DIRS = (
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".hypothesis",
    "node_modules",
    ".idea",
)
DEFAULT_EXCLUDE_FILES = (
    ".claude/doc-sync-state.json",
    ".claude/doc-sync-pending.json",
    ".claude/doc-sync-events.jsonl",
    ".claude/settings.local.json",
    ".session-lock",
)
INGEST_ALLOWED = (
    "preflight*.md",
    "preflight*.txt",
    "*.csv",
    "*.ok",
    "*.divergencia",
    "*_liberado.txt",
    "sha256_*.md",
)
INGEST_MAX_BYTES = 2_000_000
INGEST_FORBIDDEN_SEGMENTS = ("geofrea_data", "geofrea-brics_data")


# ----------------------------------------------------------------------------- helpers
def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def matches(path: str, patterns) -> bool:
    return any(glob_regex(p).match(path) for p in patterns)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


# ----------------------------------------------------------------------------- map and snapshot
def load_map(root: Path) -> dict:
    data = read_json(root / MAP_REL, None)
    if not isinstance(data, dict) or "rules" not in data:
        raise SystemExit(f"doc_sync: {MAP_REL} missing or invalid")
    return data


def candidate_files(root: Path, excl_dirs) -> list[str]:
    listed = git(root, "ls-files", "-z", "-c", "-o", "--exclude-standard")
    if listed is not None and (root / ".git").exists():
        names = [n for n in listed.split("\0") if n]
        return sorted({n for n in names if (root / n).is_file()})
    names: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in excl_dirs]
        base = Path(dirpath).relative_to(root).as_posix()
        names += [f if base == "." else f"{base}/{f}" for f in filenames]
    return sorted(names)


def excluded(rel: str, excl_dirs, excl_files) -> bool:
    parts = rel.split("/")
    if any(p in excl_dirs or p.endswith(".egg-info") for p in parts[:-1]):
        return True
    return rel in excl_files or any(fnmatch.fnmatch(parts[-1].lower(), pat) for pat in SECRET_NAMES)


def snapshot(root: Path, cmap: dict, cache: dict | None = None) -> tuple[dict, dict]:
    """Return ({path: {sha, size}}, new_cache). The cache keys on (size, mtime_ns) to skip rehashing."""
    excl_dirs = set(cmap.get("exclude_dirs", DEFAULT_EXCLUDE_DIRS))
    excl_files = set(cmap.get("exclude_files", DEFAULT_EXCLUDE_FILES))
    cache = cache or {}
    snap, new_cache = {}, {}
    for rel in candidate_files(root, excl_dirs):
        if excluded(rel, excl_dirs, excl_files):
            continue
        st = (root / rel).stat()
        hit = cache.get(rel)
        if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
            sha = hit[2]
        else:
            sha = sha256_file(root / rel)
        new_cache[rel] = [st.st_size, st.st_mtime_ns, sha]
        snap[rel] = {"sha": sha, "size": st.st_size}
    return snap, new_cache


def diff_snapshots(baseline: dict, current: dict) -> dict[str, dict]:
    changes = {}
    for rel, cur in current.items():
        old = baseline.get(rel)
        if old is None:
            changes[rel] = {"change": "added", "sha": cur["sha"], "size": cur["size"]}
        elif old["sha"] != cur["sha"]:
            changes[rel] = {"change": "modified", "sha": cur["sha"], "size": cur["size"]}
    for rel in baseline:
        if rel not in current:
            changes[rel] = {"change": "removed", "sha": None, "size": 0}
    return changes


def needs_specific_review(root: Path, rel: str, size: int, cmap: dict) -> str | None:
    if size > cmap.get("large_file_bytes", 5_000_000):
        return "large file"
    if Path(rel).suffix.lower() in BINARY_EXT:
        return "binary file"
    p = root / rel
    if size and p.is_file():
        with p.open("rb") as fh:
            if b"\0" in fh.read(8192):
                return "binary file"
    return None


def classify(root: Path, rel: str, info: dict, cmap: dict) -> dict:
    docs: list[dict] = []
    impacts: list[str] = []
    rules: list[str] = []
    module = rel.split("/")[2] if rel.startswith("src/geofrea/") and rel.count("/") >= 3 else None
    for rule in cmap["rules"]:
        if not matches(rel, rule["patterns"]):
            continue
        rules.append(rule["id"])
        impacts.append(rule.get("impact", ""))
        for doc in rule.get("docs", []):
            path = doc["path"]
            if "{phase_record}" in path:
                record = cmap.get("module_phase_records", {}).get(module or "")
                if not record:
                    continue
                path = path.replace("{phase_record}", record)
            if not any(d["path"] == path for d in docs):
                docs.append({"path": path, "when": doc.get("when", "")})
    result = {
        "change": info["change"],
        "sha": info["sha"],
        "class": "MAPPED" if rules else "REVIEW_REQUIRED",
        "rules": rules,
        "impact": sorted({i for i in impacts if i}),
        "docs": docs,
    }
    flag = (
        needs_specific_review(root, rel, info["size"], cmap)
        if info["change"] != "removed"
        else None
    )
    if flag:
        result["needs_specific_review"] = flag
    return result


# ----------------------------------------------------------------------------- state
class Ctx:
    def __init__(self, root: Path):
        self.root = root
        self.cmap = load_map(root)
        self.state = read_json(root / STATE_REL, None)
        self.pending = read_json(root / PENDING_REL, {"items": {}})

    def current(self) -> tuple[dict, dict]:
        cache = (self.state or {}).get("cache", {})
        return snapshot(self.root, self.cmap, cache)

    def changes(self) -> tuple[dict[str, dict], dict]:
        snap, cache = self.current()
        base = (self.state or {}).get("baseline", {})
        return diff_snapshots(base, snap), {"snap": snap, "cache": cache}

    def refresh_pending(self, changes: dict[str, dict], write: bool = True) -> dict:
        old = self.pending.get("items", {})
        items = {}
        for rel, info in sorted(changes.items()):
            entry = classify(self.root, rel, info, self.cmap)
            prev = old.get(rel)
            if prev and prev.get("sha") == info["sha"] and prev.get("change") == info["change"]:
                for key in ("decision", "justification", "evidence", "decided_at"):
                    if key in prev:
                        entry[key] = prev[key]
            items[rel] = entry
        self.pending = {"updated_at": now(), "items": items}
        if write:
            write_json(self.root / PENDING_REL, self.pending)
        return items


def problems_for(ctx: Ctx, changes: dict[str, dict], items: dict) -> list[str]:
    root, issues = ctx.root, []
    changed = set(changes)
    for rel in sorted(changes):
        entry = items.get(rel)
        if entry is None or not entry.get("decision"):
            issues.append(f"{rel}: no decision")
            continue
        decision, just = entry["decision"], (entry.get("justification") or "").strip()
        if decision not in DECISIONS:
            issues.append(f"{rel}: invalid decision {decision}")
        elif not just:
            issues.append(f"{rel}: decision {decision} without justification")
        elif decision == "UPDATED":
            cands = [d["path"] for d in entry["docs"]]
            evidence = entry.get("evidence") or ""
            ok = any(
                c != rel and (c in changed or any(matches(x, [c]) for x in changed - {rel}))
                for c in cands
            )
            ok = ok or any(x in evidence for x in changed - {rel} if x.startswith("docs/"))
            if not ok:
                issues.append(f"{rel}: UPDATED but none of its candidate documents changed {cands}")
        elif decision in OPEN_DECISIONS:
            ev = entry.get("evidence") or ""
            if not any(doc in ev and (root / doc).exists() for doc in OPEN_DECISION_DOCS):
                issues.append(
                    f"{rel}: {decision} must cite docs/STATUS.md or docs/OPEN_QUESTIONS.md in evidence"
                )
    issues += reference_issues(ctx)
    return issues


def reference_issues(ctx: Ctx) -> list[str]:
    root, issues = ctx.root, []
    if not (root / "docs/STATUS.md").exists():
        issues.append("docs/STATUS.md is missing")
    if (root / "docs/PROGRESS.json").exists():
        issues.append("docs/PROGRESS.json still exists (STATUS.md is the only manual state)")
    for rule in ctx.cmap["rules"]:
        for doc in rule.get("docs", []):
            p = doc["path"]
            if not any(c in p for c in "*{<") and not (root / p).exists():
                issues.append(f"map rule {rule['id']}: document {p} does not exist")
    status = root / "docs/STATUS.md"
    if status.exists():
        for ref in sorted(
            set(re.findall(r"`(docs/[\w./-]+\.(?:md|json))`", status.read_text(encoding="utf-8")))
        ):
            if not (root / ref).exists():
                issues.append(f"docs/STATUS.md cites {ref}, which does not exist")
    readme = root / "docs/README.md"
    if readme.exists():
        for ref in re.findall(
            r"^\| `([\w.-]+\.(?:md|json))`", readme.read_text(encoding="utf-8"), re.MULTILINE
        ):
            if not (root / "docs" / ref).exists():
                issues.append(f"docs/README.md lists {ref}, which does not exist")
    return issues


# ----------------------------------------------------------------------------- commands
def need_state(ctx: Ctx) -> None:
    if ctx.state is None:
        raise SystemExit("doc_sync: no baseline; run `doc_sync.py init` first")


def cmd_init(args) -> int:
    ctx = Ctx(args.root)
    if ctx.state is not None and not args.force:
        print("doc_sync: baseline already exists (use --force to replace it)")
        return 1
    snap, cache = ctx.current()
    head = (git(args.root, "rev-parse", "HEAD") or "").strip()
    write_json(
        args.root / STATE_REL,
        {"baseline": snap, "cache": cache, "head": head, "finalized_at": now(), "files": len(snap)},
    )
    write_json(args.root / PENDING_REL, {"items": {}})
    print(f"doc_sync: baseline of {len(snap)} file(s) at HEAD {head[:7] or '-'}")
    return 0


def status_head(root: Path, lines: int = 70) -> str:
    p = root / "docs/STATUS.md"
    if not p.exists():
        return "docs/STATUS.md is MISSING."
    text = p.read_text(encoding="utf-8").splitlines()
    more = (
        f"\n[... {len(text) - lines} more line(s) in docs/STATUS.md]" if len(text) > lines else ""
    )
    return "\n".join(text[:lines]) + more


def session_summary(ctx: Ctx) -> str:
    root = ctx.root
    out = []
    if (root / ".session-lock").exists():
        out.append(
            "WARNING: .session-lock present: a concurrent session may be writing shared documents. Do not write without coordination."
        )
    head = (git(root, "rev-parse", "--short", "HEAD") or "?").strip()
    branch = (git(root, "branch", "--show-current") or "?").strip()
    out.append(f"doc_sync session-start: branch {branch}, HEAD {head}")
    if ctx.state is None:
        out.append(
            "No documentation-sync baseline: run `python scripts/maintenance/doc_sync.py init`."
        )
    else:
        changes, _ = ctx.changes()
        base_head = (ctx.state.get("head") or "")[:7]
        out.append(
            f"Last synchronized cycle: {ctx.state.get('finalized_at')} at HEAD {base_head or '-'}."
        )
        if base_head and base_head != head:
            log = git(root, "log", "--oneline", f"{ctx.state['head']}..HEAD")
            n = len(log.splitlines()) if log else 0
            out.append(
                f"{n} commit(s) since the last cycle (content snapshots, not commits, decide what is pending)."
            )
        if changes:
            out.append(
                f"PENDING: {len(changes)} change(s) not synchronized. Review before starting new work: run `doc_sync.py impact`, update the documents the map points to, `review`, `validate`, `finalize`."
            )
            for rel in sorted(changes)[:15]:
                out.append(f"  {changes[rel]['change'][0].upper()} {rel}")
            if len(changes) > 15:
                out.append(f"  ... and {len(changes) - 15} more")
        else:
            out.append("No pending documentation changes.")
    out.append("--- docs/STATUS.md ---")
    out.append(status_head(root))
    return "\n".join(out)


def cmd_session_start(args) -> int:
    try:
        text = session_summary(Ctx(args.root))
    except BaseException as exc:  # noqa: BLE001  # a failing check must say so, never look like a clean state
        text = f"doc_sync session-start FAILED: {exc!r}. Treat the documentation state as unknown."
    if args.hook:
        print(
            json.dumps(
                {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
            )
        )
    else:
        print(text)
    return 0


def format_item(rel: str, e: dict) -> str:
    flag = {"added": "A", "modified": "M", "removed": "D"}[e["change"]]
    docs = ", ".join(d["path"] for d in e["docs"]) or "(none mapped)"
    extra = f" [{e['needs_specific_review']}]" if e.get("needs_specific_review") else ""
    dec = e.get("decision") or "UNDECIDED"
    return f"{flag} {rel} [{e['class']}]{extra}\n    docs: {docs}\n    decision: {dec}" + (
        f" - {e['justification']}" if e.get("justification") else ""
    )


def cmd_impact(args) -> int:
    ctx = Ctx(args.root)
    need_state(ctx)
    changes, _ = ctx.changes()
    items = ctx.refresh_pending(changes)
    print(f"doc_sync impact: {len(items)} change(s) since {ctx.state.get('finalized_at')}")
    for rel, e in items.items():
        print(format_item(rel, e))
    return 0


def cmd_report(args) -> int:
    ctx = Ctx(args.root)
    need_state(ctx)
    changes, _ = ctx.changes()
    items = ctx.refresh_pending(changes)
    if args.json:
        print(json.dumps(items, indent=1, sort_keys=True))
        return 0
    undecided = sum(1 for e in items.values() if not e.get("decision"))
    print(f"doc_sync report: {len(items)} change(s), {undecided} undecided")
    for rel, e in items.items():
        print(format_item(rel, e))
    return 0


def cmd_review(args) -> int:
    ctx = Ctx(args.root)
    need_state(ctx)
    if args.decision not in DECISIONS:
        raise SystemExit(f"doc_sync: decision must be one of {DECISIONS}")
    if not args.justification.strip():
        raise SystemExit("doc_sync: a justification is required")
    changes, _ = ctx.changes()
    items = ctx.refresh_pending(changes, write=False)
    picked = [rel for rel in items if any(rel == p or matches(rel, [p]) for p in args.path)]
    if not picked:
        raise SystemExit("doc_sync: no pending change matches the given path(s)")
    for rel in picked:
        items[rel].update(
            decision=args.decision, justification=args.justification, decided_at=now()
        )
        if args.evidence:
            items[rel]["evidence"] = args.evidence
    write_json(args.root / PENDING_REL, {"updated_at": now(), "items": items})
    print(f"doc_sync: {len(picked)} change(s) marked {args.decision}")
    return 0


def run_validate(ctx: Ctx):
    need_state(ctx)
    changes, extra = ctx.changes()
    items = ctx.refresh_pending(changes)
    return changes, items, problems_for(ctx, changes, items), extra


def cmd_validate(args) -> int:
    ctx = Ctx(args.root)
    changes, items, issues, _ = run_validate(ctx)
    for issue in issues:
        print(f"FAIL {issue}")
    open_items = [r for r, e in items.items() if e.get("decision") in OPEN_DECISIONS]
    print(
        f"doc_sync validate: {len(changes)} change(s), {len(issues)} problem(s), {len(open_items)} carried open item(s)"
    )
    return 1 if issues else 0


def cmd_finalize(args) -> int:
    ctx = Ctx(args.root)
    changes, items, issues, extra = run_validate(ctx)
    if issues:
        for issue in issues:
            print(f"FAIL {issue}")
        print("doc_sync finalize: refused")
        return 1
    carried = {r: e for r, e in items.items() if e.get("decision") in OPEN_DECISIONS}
    head = (git(args.root, "rev-parse", "HEAD") or "").strip()
    write_json(
        args.root / STATE_REL,
        {
            "baseline": extra["snap"],
            "cache": extra["cache"],
            "head": head,
            "finalized_at": now(),
            "files": len(extra["snap"]),
            "carried_open": sorted(carried),
        },
    )
    write_json(args.root / PENDING_REL, {"items": {}})
    print(
        f"doc_sync finalize: cycle closed, {len(changes)} change(s) synchronized, {len(carried)} open item(s) carried in STATUS/OQ"
    )
    if touches_continuity(items):
        print(
            "memory index: review the project continuity index if paths, rules, architecture or the resume procedure changed (reminder only; nothing is read or written)"
        )
    return 0


def cmd_ingest_external(args) -> int:
    root = args.root
    run_id = args.run_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", run_id):
        raise SystemExit("doc_sync: --run-id must be a simple identifier")
    dest = root / "docs/evidence/execution" / run_id
    manifest_path = dest / "ingested.json"
    manifest = read_json(manifest_path, {"run_id": run_id, "files": []})
    added = []
    for raw in args.file:
        src = Path(raw)
        parts = [p.lower() for p in src.parts]
        if any(seg in parts for seg in INGEST_FORBIDDEN_SEGMENTS):
            raise SystemExit(
                f"doc_sync: {src.name}: files under a data directory are never ingested"
            )
        if not src.is_file():
            raise SystemExit(f"doc_sync: {raw}: not a file (directories are never traversed)")
        if not any(fnmatch.fnmatch(src.name.lower(), pat) for pat in INGEST_ALLOWED):
            raise SystemExit(
                f"doc_sync: {src.name}: not an authorized status-evidence file {INGEST_ALLOWED}"
            )
        size = src.stat().st_size
        if size > INGEST_MAX_BYTES:
            raise SystemExit(f"doc_sync: {src.name}: larger than {INGEST_MAX_BYTES} bytes")
        if src.suffix.lower() not in (".ok", ".divergencia"):
            if size == 0:
                raise SystemExit(f"doc_sync: {src.name}: empty evidence file")
            try:
                src.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raise SystemExit(f"doc_sync: {src.name}: not UTF-8 text")
        digest = sha256_file(src)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / src.name)
        manifest["files"] = [f for f in manifest["files"] if f["name"] != src.name] + [
            {
                "name": src.name,
                "sha256": digest,
                "size": size,
                "ingested_at": now(),
                "note": args.note or "",
            }
        ]
        added.append(src.name)
    write_json(manifest_path, manifest)
    print(
        f"doc_sync ingest-external: run {run_id}, {len(added)} file(s) preserved in docs/evidence/execution/{run_id}: {', '.join(added)}"
    )
    print(
        "Next: update the documents the evidence affects (STATUS first), then impact/review/validate/finalize."
    )
    return 0


def stop_decision(root: Path, stop_hook_active: bool) -> dict | None:
    """Return the hook JSON to print, or None to let the session stop."""
    try:
        ctx = Ctx(root)
        if ctx.state is None:
            return {
                "systemMessage": "doc_sync: no baseline; run `python scripts/maintenance/doc_sync.py init`."
            }
        changes, _ = ctx.changes()
        items = ctx.refresh_pending(changes)
        issues = problems_for(ctx, changes, items) if changes else []
        if not changes:
            return None
        detail = f"{len(changes)} unsynchronized change(s), {len(issues)} problem(s)."
        if stop_hook_active:
            return {
                "systemMessage": f"doc_sync: stopping with the documentation sync still open ({detail}). The next session start will report it."
            }
        reason = (
            f"Documentation sync pending: {detail} Run `python scripts/maintenance/doc_sync.py impact`, update only the documents "
            "whose content really changed (the map lists candidates), record each decision with `doc_sync.py review`, then run "
            "`validate` and `finalize`. Do not run heavy tests for this."
        )
        return {"decision": "block", "reason": reason}
    except BaseException as exc:  # noqa: BLE001  # a failing check never counts as a completed sync
        if stop_hook_active:
            return {
                "systemMessage": f"doc_sync stop-check failed ({exc!r}); the sync is NOT confirmed."
            }
        return {
            "decision": "block",
            "reason": f"doc_sync stop-check failed: {exc!r}. The sync is not confirmed; fix the script or run the cycle by hand.",
        }


def cmd_stop_check(args) -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    out = stop_decision(args.root, bool(data.get("stop_hook_active")))
    if out:
        print(json.dumps(out))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--root", type=Path, default=REPO, help="repository root (tests use a temporary one)"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("session-start")
    p.add_argument("--hook", action="store_true", help="emit the SessionStart hook JSON")
    sub.add_parser("impact")
    p = sub.add_parser("report")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("review")
    p.add_argument(
        "--path",
        action="append",
        required=True,
        help="path or glob of pending changes (repeatable)",
    )
    p.add_argument("--decision", required=True, choices=DECISIONS)
    p.add_argument("--justification", required=True)
    p.add_argument("--evidence", default="")
    sub.add_parser("validate")
    sub.add_parser("finalize")
    p = sub.add_parser("ingest-external")
    p.add_argument("--run-id", required=True)
    p.add_argument(
        "--file", action="append", required=True, help="explicit evidence file (repeatable)"
    )
    p.add_argument("--note", default="")
    sub.add_parser("stop-check")
    return ap


COMMANDS = {
    "init": cmd_init,
    "session-start": cmd_session_start,
    "impact": cmd_impact,
    "report": cmd_report,
    "review": cmd_review,
    "validate": cmd_validate,
    "finalize": cmd_finalize,
    "ingest-external": cmd_ingest_external,
    "stop-check": cmd_stop_check,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.root = Path(args.root).resolve()
    return COMMANDS[args.cmd](args)


if __name__ == "__main__":
    start = time.perf_counter()
    code = main()
    sys.exit(code)
