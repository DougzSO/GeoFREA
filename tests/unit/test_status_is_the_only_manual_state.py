"""STATUS.md is the only manual source of operational state (CONVENTIONS, "Where status lives").

METHODOLOGY Section 12 and the comments of the config files carry no state term, the phase records carry no status line,
no second progress file exists and no normative text points to the retired PROGRESS.json. STATUS keeps the vocabulary
and the COMMAND 308 matrix consistent. `parameters.json` is out of scope: its `status` values are the verification
vocabulary of one parameter, not the state of a phase, a country or a milestone.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATUS = REPO / "docs" / "STATUS.md"
PHASE_STATUSES = {
    "not_started",
    "in_progress",
    "built_pending_conformance",
    "conformant",
    "rework_required",
}
RUN_STATUSES = {"not_run", "ran_with_issues", "ran_clean", "n/a"}
MILESTONES = ["V2-0", "V2-1", "V2-2", "V2-3", "V2-4", "V2-5", "V3-P"]
PHASES = [
    "core",
    "F1",
    "F1b",
    "F2a",
    "F2b",
    "F3",
    "F4",
    "F5",
    "F6",
    "F7",
    "F7b",
    "F8",
    "M1",
    "M2",
    "M3",
]
STATE_TERMS = re.compile(
    r"not started|in progress|\bbuilt\b|pending|state as of|not yet|not built|not implemented"
    r"|to be (?:built|implemented)|still to|currently|\bwip\b",
    re.IGNORECASE,
)
STATUS_LINE = re.compile(r"^\s*(?:\*\*)?(?:status|state)(?:\*\*)?\s*[:=]", re.IGNORECASE)
STATE_SECTION = re.compile(r"^##\s+(history|known issues)\b", re.IGNORECASE | re.MULTILINE)


def state_terms(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in STATE_TERMS.finditer(text)})


def roadmap_section(methodology: str) -> str:
    start = methodology.index("## 12. Milestones")
    return methodology[start : methodology.index("## 13.", start)]


def yaml_comments(text: str) -> str:
    return "\n".join(line.split("#", 1)[1] for line in text.splitlines() if "#" in line)


def status_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if STATUS_LINE.match(line)]


def state_sections(text: str) -> list[str]:
    return [m.group(0).strip() for m in STATE_SECTION.finditer(text)]


def table_rows(text: str, heading: str) -> list[list[str]]:
    """Cells of the data rows of the first table after `## heading`."""
    body = text.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
    rows = [
        [c.strip() for c in line.strip().strip("|").split("|")]
        for line in body.splitlines()
        if line.startswith("|")
    ]
    return [r for r in rows[2:]]


def text_of_status() -> str:
    return STATUS.read_text(encoding="utf-8")


def test_status_exists_and_progress_is_gone():
    assert STATUS.is_file()
    assert not (REPO / "docs" / "PROGRESS.json").exists()


def test_no_second_manual_progress_source():
    docs = REPO / "docs"
    rivals = [
        p.name
        for p in docs.glob("*")
        if p.is_file()
        and re.search(r"progress|handoff|status", p.name, re.IGNORECASE)
        and p.name != "STATUS.md"
    ]
    assert not rivals, f"STATUS.md is the only manual state: {rivals}"
    assert not list(docs.glob("STATUS*.json"))


def test_state_terms_stay_out_of_methodology_section_12_and_config_comments():
    methodology = (REPO / "docs" / "METHODOLOGY.md").read_text(encoding="utf-8")
    found = {"METHODOLOGY section 12": state_terms(roadmap_section(methodology))}
    for path in sorted((REPO / "config").glob("*.yaml")):
        found[f"config/{path.name}"] = state_terms(yaml_comments(path.read_text(encoding="utf-8")))
    offenders = {where: terms for where, terms in found.items() if terms}
    assert not offenders, f"state belongs in docs/STATUS.md, not here: {offenders}"


def test_the_detector_flags_an_inserted_state_phrase():
    assert state_terms(yaml_comments("key: 1  # not started")) == ["not started"]
    assert state_terms(yaml_comments("# State as of 2026-10-08")) == ["state as of"]
    assert state_terms(
        roadmap_section("## 12. Milestones\n| MS-0 | x | in progress |\n## 13. x")
    ) == ["in progress"]
    assert status_lines("**Status:** built") == ["**Status:** built"]
    assert state_sections("## History\n- x\n## Known issues\n") == ["## History", "## Known issues"]
    assert state_sections("## Active implementation decisions\n") == []


def test_phase_records_carry_no_status_line_history_or_known_issues():
    offenders = {}
    for path in sorted((REPO / "docs" / "phases").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        found = status_lines(text) + state_sections(text)
        if found:
            offenders[path.name] = found
    assert not offenders, f"phase records record decisions, not status: {offenders}"


def test_no_normative_text_points_to_progress_json():
    scanned = [
        REPO / "CLAUDE.md",
        REPO / "README.md",
        REPO / "main.py",
        *sorted((REPO / "config").glob("*.yaml")),
    ]
    scanned += [p for p in sorted((REPO / "docs").glob("*.md"))] + sorted(
        (REPO / "docs" / "phases").glob("*.md")
    )
    scanned += sorted((REPO / "docs" / "figures").glob("*.md")) + sorted(
        (REPO / "scripts").rglob("*.py")
    )
    scanned = [
        p for p in scanned if p.name != "doc_sync.py"
    ]  # the sync tool names the retired file to flag it
    offenders = [
        str(p.relative_to(REPO))
        for p in scanned
        if "PROGRESS" in p.read_text(encoding="utf-8", errors="replace")
    ]
    # docs/evidence reports are historical records and keep the name they were written with.
    assert not offenders, f"retired PROGRESS.json still cited: {offenders}"


def test_status_lists_every_milestone_and_phase_with_the_conventions_vocabulary():
    text = text_of_status()
    milestones = table_rows(text, "Milestones")
    assert [r[0] for r in milestones] == MILESTONES
    assert {r[2] for r in milestones} <= PHASE_STATUSES | {"complete"}
    phases = table_rows(text, "Phases")
    assert [r[0] for r in phases] == PHASES
    assert {r[2] for r in phases} <= PHASE_STATUSES
    for row in phases:
        record = row[3].strip("`")
        assert record == "none yet" or (REPO / record).is_file(), record
        assert len(row[4]) <= 300


def test_status_country_matrix_uses_the_run_vocabulary():
    rows = table_rows(text_of_status(), "Country runs")
    assert [r[0] for r in rows][:2] == ["F1", "F1b"]
    for row in rows:
        assert len(row) == 5
        assert set(row[1:]) <= RUN_STATUSES, row
    assert {r[0] for r in rows} <= set(PHASES)


def test_semantics_conformance_is_not_derived_from_a_run_marker():
    text = text_of_status()
    assert ".ok" in text and "does not make a phase conformant" in text
    for phrase in (
        "code implementation",
        "methodological conformance",
        "run result",
        "scientific validation",
    ):
        assert phrase in text


def matrix_308(text: str | None = None) -> dict[tuple[str, str], str]:
    return {
        (r[0], r[1]): r[2] for r in table_rows(text or text_of_status(), "COMMAND 308 execution")
    }


def matrix_problems(m: dict[tuple[str, str], str]) -> list[str]:
    problems = []
    if set(m) != {(c, s) for c in ("PRT", "IND", "BRA") for s in ("0p05deg", "0p1deg")}:
        problems.append("matrix is not country x scale")
    done = {k for k, v in m.items() if v.startswith("Completed")}
    for country in ("PRT", "IND", "BRA"):
        if (country, "0p1deg") in done and (country, "0p05deg") not in done:
            problems.append(f"{country} 0p1deg completed before 0p05deg")
    if ("BRA", "0p05deg") in done and not {("IND", "0p05deg"), ("IND", "0p1deg")} <= done:
        problems.append("BRA released before IND")
    problems += [
        f"{k} completed without a confirmed .ok" for k in done if "`.ok` confirmed" not in m[k]
    ]
    return problems


def test_the_308_matrix_is_complete_and_dependency_consistent():
    assert matrix_problems(matrix_308()) == []


def test_the_308_section_keeps_prerequisites_and_marks_the_ram_measurement_historical():
    text = text_of_status().split("## COMMAND 308 execution", 1)[1]
    for needle in (
        "1.5 GB",
        "0.6 GB",
        "Protected Planet API key",
        "GEOFREA_MEMORY_CAPS=0",
        "(i), (iv) and (v)",
    ):
        assert needle in text, needle
    for line in text.splitlines():
        if "1.11 GB" in line:
            assert "historical" in line and "never a current condition" in line


def test_the_308_matrix_check_catches_an_inconsistent_state():
    broken = text_of_status().replace(
        "| IND | 0p1deg | Completed; `.ok` confirmed |",
        "| IND | 0p1deg | Pending |",
    )
    assert matrix_problems(matrix_308(broken)) == ["BRA released before IND"]
    no_ok = text_of_status().replace(
        "| PRT | 0p1deg | Completed; `.ok` confirmed |", "| PRT | 0p1deg | Completed |"
    )
    assert matrix_problems(matrix_308(no_ok)) == [
        "('PRT', '0p1deg') completed without a confirmed .ok"
    ]
