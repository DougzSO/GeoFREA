import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "maintenance" / "status_sync.py"
spec = importlib.util.spec_from_file_location("status_sync", SCRIPT)
status_sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(status_sync)


def fixture_repo(tmp_path, safe_root=True):
    root = tmp_path / "repo"
    docs = root / "docs"
    local = root / ".claude"
    ext = tmp_path / "external"
    docs.mkdir(parents=True)
    local.mkdir()
    ext.mkdir()

    (docs / "STATUS.md").write_text(
        "<!-- status-ledger:begin -->\n"
        "| ID | State | Note |\n|---|---|---|\n"
        "| OQ-50 | CLOSED_WITH_DEVIATION | accepted for one case only |\n"
        "| G27 | NEXT_PREPARED_NOT_DONE | next task; prepared but not executed |\n"
        "<!-- status-ledger:end -->\n",
        encoding="utf-8",
    )
    (docs / "DOC_SYNC_MAP.json").write_text(
        '{"status_projections": {'
        '"OQ-50": ['
        '{"path":"docs/OPEN_QUESTIONS.md","row_key":"OQ-50","mode":"table_or_block"},'
        '{"path":"docs/METHODOLOGY.md","mode":"block"}'
        '],'
        '"G27": [{"path":"@external_queue","mode":"queue"}]'
        '}}',
        encoding="utf-8",
    )
    (docs / "OPEN_QUESTIONS.md").write_text(
        "| ID | Status | Question |\n|---|---|---|\n"
        "| OQ-50 | OPEN | D-49 stability |\n",
        encoding="utf-8",
    )
    (docs / "METHODOLOGY.md").write_text("# Methods\n\nD-69 evidence.\n", encoding="utf-8")
    (docs / "LIMITATIONS.md").write_text("# Limitations\n\nUnrelated text.\n", encoding="utf-8")

    queue = ext / "GFB_PROXIMA_SESSAO.md"
    queue.write_text("# Queue\n\n- [PRÓXIMA] OLD — old task\n- G28 — later\n", encoding="utf-8")

    allowed = [str(ext)] if safe_root else [str(tmp_path / "not-allowed")]
    (local / "doc-sync-local.json").write_text(
        '{"queue_path":' + repr(str(queue)).replace("'", '"') +
        ',"external_roots":' + __import__("json").dumps(allowed) + '}',
        encoding="utf-8",
    )
    return root, queue


def test_only_mapped_documents_are_updated_and_projection_is_idempotent(tmp_path):
    root, queue = fixture_repo(tmp_path)
    before = (root / "docs" / "LIMITATIONS.md").read_text(encoding="utf-8")

    first = status_sync.sync_project(root)
    assert "docs/OPEN_QUESTIONS.md" in first
    assert "docs/METHODOLOGY.md" in first
    assert "external:GFB_PROXIMA_SESSAO.md" in first

    oq = (root / "docs" / "OPEN_QUESTIONS.md").read_text(encoding="utf-8")
    methods = (root / "docs" / "METHODOLOGY.md").read_text(encoding="utf-8")
    assert "| OQ-50 | CLOSED_WITH_DEVIATION |" in oq
    assert "accepted for one case only" in methods
    assert (root / "docs" / "LIMITATIONS.md").read_text(encoding="utf-8") == before
    assert "[PRÓXIMA] G27" in queue.read_text(encoding="utf-8")

    assert status_sync.sync_project(root) == []


def test_projection_block_is_byte_stable_and_keeps_earlier_entries(tmp_path):
    import json

    root, _queue = fixture_repo(tmp_path)
    status = root / "docs" / "STATUS.md"
    map_path = root / "docs" / "DOC_SYNC_MAP.json"
    oq_path = root / "docs" / "OPEN_QUESTIONS.md"

    def add(key):
        status.write_text(
            status.read_text(encoding="utf-8").replace(
                "<!-- status-ledger:end -->",
                f"| {key} | CLOSED | note {key} |\n<!-- status-ledger:end -->",
            ),
            encoding="utf-8",
        )
        mapping = json.loads(map_path.read_text(encoding="utf-8"))
        mapping["status_projections"][key] = [
            {"path": "docs/OPEN_QUESTIONS.md", "row_key": key, "mode": "table_or_block"}
        ]
        map_path.write_text(json.dumps(mapping), encoding="utf-8")

    add("OQ-51")
    status_sync.sync_project(root)
    after_first = oq_path.read_bytes()
    assert status_sync.sync_project(root) == []
    assert oq_path.read_bytes() == after_first

    # A later entry must not drop the rows projected earlier.
    add("OQ-52")
    status_sync.sync_project(root)
    text = oq_path.read_text(encoding="utf-8")
    assert "| OQ-51 | CLOSED |" in text and "| OQ-52 | CLOSED |" in text
    after_second = oq_path.read_bytes()
    assert status_sync.sync_project(root) == []
    assert oq_path.read_bytes() == after_second


def test_external_queue_must_be_inside_configured_root(tmp_path):
    root, _queue = fixture_repo(tmp_path, safe_root=False)
    try:
        status_sync.sync_project(root)
    except ValueError as exc:
        assert "outside configured external_roots" in str(exc)
    else:
        raise AssertionError("External queue outside configured roots was accepted.")


def test_conflicting_table_projection_targets_fail_closed(tmp_path):
    import json

    root, _queue = fixture_repo(tmp_path)
    map_path = root / "docs" / "DOC_SYNC_MAP.json"
    mapping = json.loads(map_path.read_text(encoding="utf-8"))
    mapping["status_projections"]["G27"] = [
        {
            "path": "docs/OPEN_QUESTIONS.md",
            "row_key": "OQ-50",
            "mode": "table_or_block",
        }
    ]
    map_path.write_text(json.dumps(mapping), encoding="utf-8")

    try:
        status_sync.sync_project(root)
    except ValueError as exc:
        assert "Conflicting status projection target" in str(exc)
        assert "OQ-50 and G27" in str(exc)
    else:
        raise AssertionError("Conflicting ownership of a table cell was accepted.")


def test_the_deferred_to_v3_state_is_projected_unchanged(tmp_path):
    root, _queue = fixture_repo(tmp_path)
    status = root / "docs" / "STATUS.md"
    status.write_text(
        status.read_text(encoding="utf-8").replace("CLOSED_WITH_DEVIATION", "DEFERRED_TO_V3"),
        encoding="utf-8",
    )

    status_sync.sync_project(root)

    oq = (root / "docs" / "OPEN_QUESTIONS.md").read_text(encoding="utf-8")
    assert "| OQ-50 | DEFERRED_TO_V3 |" in oq
