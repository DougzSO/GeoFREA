# DOC_SYNC_POLICY.md: GeoFREA

How documentation stays synchronized with the repository. The mechanism is `scripts/maintenance/doc_sync.py`, the routing rules are `docs/DOC_SYNC_MAP.json`, and the end of every task is gated by the Claude Code `Stop` hook.

## Principles

- `docs/STATUS.md` is the only manual source of operational state. It does not replace any scientific document (authority table in `docs/CONVENTIONS.md`).
- The tool detects and routes; it never writes document content and never approves anything. The semantic decision is taken by the session, from the map and the evidence.
- A change is detected by content: a SHA-256 snapshot of the files of the repository (tracked and untracked, ignored paths and secrets excluded), independent of commits. Committing an already synchronized change is not a new change; any new edit is.
- A path that no rule of the map matches is `REVIEW_REQUIRED`, never ignored. Files that are binary or larger than `large_file_bytes` are flagged for specific review.

## Cycle

1. **Start**: read `docs/STATUS.md` and `docs/README.md`; the `SessionStart` hook runs `doc_sync.py session-start` (state, baseline, pending changes). Pending changes of an earlier session are reviewed before new work.
2. **During**: after each logical batch, `doc_sync.py impact` lists the changed files and the documents the map points to. Update only the documents whose authority or content really changed.
3. **Before ending**: `report`, check STATUS, METHODOLOGY (only with the owner's authorization), OQs, limitations and phase records; then record one decision per changed file with `review --path <path or glob> --decision <D> --justification <text> [--evidence <ref>]`; `validate`; the relevant documentation tests; `finalize`.
4. **Stop gate**: `doc_sync.py stop-check` blocks the end of the task while a change is unsynchronized or a decision is invalid. With `stop_hook_active` it does not block again (no loop); the pending state is reported at the next session start. A failing script is reported as an unconfirmed sync, never as a completed one.

Listing the impacts does not end the cycle. For each candidate document the session evaluates individually whether it was really affected, updates those whose authority or content changed, records `NO_UPDATE_REQUIRED` with a justification when no edit is needed, keeps scientific and methodological decisions under the owner's approval, and checks the coherence between sources before `finalize`. There is no indiscriminate cascade and no duplicated content.

`finalize` prints a non-blocking reminder to review the project continuity index (assistant memory, outside the repository) when a synchronized change touches governance or continuity files. The tool never reads or writes that memory, and the memory is not a source of state: it holds paths, hierarchy and resume rules only.

Decisions: `UPDATED` (a candidate document changed), `NO_UPDATE_REQUIRED` (the analysis shows no documentary content changed), `OWNER_DECISION_REQUIRED` and `EVIDENCE_PENDING` (the item must be reflected in `docs/STATUS.md` or `docs/OPEN_QUESTIONS.md`, cited in `--evidence`; never inferred or approved automatically).

## Local state

`.claude/doc-sync-state.json` (baseline fingerprints) and `.claude/doc-sync-pending.json` (decisions of the open cycle) are untracked (`.git/info/exclude`) and hold no secrets or data paths. `.claude/settings.local.json` holds the hook registration and any local path.

`.claude/doc-sync-events.jsonl` (untracked, in `.git/info/exclude`, `exclude_files` of the map and `DEFAULT_EXCLUDE_FILES`, so never in a snapshot) is the event log of the hook wrapper: one JSON line per `SessionStart` or `Stop` invocation with only `event`, UTC `ts`, `outcome` (`allow`, `block`, `error`) and `exit_code` (that of the checker; the wrapper itself always exits 0). It holds no prompt, transcript, tool input, path or hook stdin, and a failure to write it never changes the hook result. It is the proof that Claude Code invoked the hook.

## External evidence

The hooks watch the repository only. A run outside it (for example the COMMAND 308 execution in an external shell) is brought in explicitly: `doc_sync.py ingest-external --run-id <id> --file <evidence file> [--file ...]`. Only status evidence is accepted (preflight reports, divergence tables, release markers, `.ok` evidence, SHA-256 tables), one named file at a time, never a directory and never under a data directory. The file is preserved in `docs/evidence/execution/<id>/` with its SHA-256, and the session then updates the documents it affects.

## Limits

No heavy test runs from a hook. The tool does not judge scientific meaning; the choice of `NO_UPDATE_REQUIRED` is a recorded, reviewable claim.

## STATUS-driven selective projection (2026-12-05)

`docs/STATUS.md` is the sole manually edited source of task states. Its
`status-ledger` block is the structured state register. `scripts/maintenance/status_sync.py`
reads `status_projections` from `docs/DOC_SYNC_MAP.json` and updates only explicitly mapped
documents and fields. It runs at SessionStart and Stop, but writes nothing when the mapped
targets are already consistent.

A task absent from the projection map does not trigger edits in unrelated documents.
Mapped state cells and generated projection blocks are machine-maintained. Scientific prose,
equations, evidence claims and limitations remain subject to semantic review; the projector
never invents or rewrites them. The generated projection block is never scanned as a table
owning a row, so two consecutive runs produce identical bytes. The existing `doc_sync.py` continues to detect changes,
route candidate documents, and require review/classification before finalization.

For the GFB, only the configured `[PR?XIMA]` line of `GFB_PROXIMA_SESSAO.md` is projected
from the G27 entry in STATUS. The remainder of the historical queue is preserved.

## Projection ownership and collision prevention

Each status table cell has one authoritative STATUS ledger owner. The synchronizer
validates this rule before writing and fails closed if two ledger entries claim the
same document row. Multiple related decisions may be projected together into a
generated status block, rather than competing for one reviewer-matrix status cell.
