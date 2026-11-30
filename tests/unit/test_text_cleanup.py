"""The text of `src/` and `config/` points at files that exist, and carries nothing the v2 work tree no longer has."""

import ast
import re
from pathlib import Path

import pytest

from geofrea.core import paths
from geofrea.core.code_fingerprint import PHASE_CODE_ROOTS
from geofrea.core.scale import SCALE_DEPENDENT_PHASES

REPO = Path(__file__).resolve().parents[2]
SOURCES = sorted((REPO / "src" / "geofrea").rglob("*.py"))
CONFIG = sorted(p for p in (REPO / "config").rglob("*") if p.suffix in (".json", ".yaml", ".yml"))


def _strings(path: Path):
    """The string constants of a module that are not docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.value


@pytest.mark.unit
def test_every_script_a_message_names_exists():
    missing = [
        (path.name, script)
        for path in SOURCES
        for text in _strings(path)
        for script in re.findall(r"(?<!tag v1\.1: )scripts/[\w/]+\.(?:py|ps1)", text)
        if not (REPO / script).is_file()
    ]
    assert missing == []


@pytest.mark.unit
def test_every_script_the_configuration_cites_for_a_value_exists_or_names_its_tag():
    text = (REPO / "config" / "parameters.json").read_text(encoding="utf-8")
    cited = re.findall(r"(?<!tag v1\.1: )scripts/[\w/]+\.py", text)
    assert [s for s in cited if not (REPO / s).is_file()] == []


@pytest.mark.unit
def test_a_report_of_the_removed_audit_folder_is_cited_only_in_its_tag():
    stale = [
        path.relative_to(REPO).as_posix()
        for path in [*SOURCES, *CONFIG]
        if re.search(r"(?<!tag v1\.1: )docs/_audit", path.read_text(encoding="utf-8"))
    ]
    assert stale == []


@pytest.mark.unit
def test_a_cited_evidence_report_exists():
    missing = [
        (path.name, report)
        for path in [*SOURCES, *CONFIG]
        for report in re.findall(r"docs/evidence/[\w/\-]+\.md", path.read_text(encoding="utf-8"))
        if not (REPO / report).is_file()
    ]
    assert missing == []


@pytest.mark.unit
def test_the_lint_keeps_no_allowance_list_for_the_ids_of_v1():
    assert not (REPO / "scripts" / "maintenance" / "lint_legacy_ids.txt").exists()
    assert "legacy" not in (REPO / "scripts" / "maintenance" / "lint_docs.py").read_text(encoding="utf-8").lower()


@pytest.mark.unit
def test_only_registered_phases_depend_on_the_scale_and_no_cross_country_path_remains():
    assert SCALE_DEPENDENT_PHASES <= set(PHASE_CODE_ROOTS)
    assert not [name for name in dir(paths) if name.startswith("cross_country")]
