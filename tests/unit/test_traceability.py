"""A-13: a function that implements a methodology item cites it in its docstring (`Implements: M-F5-03.`)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "geofrea"
ITEM = re.compile(r"\b[A-Z]-(?:[A-Z]\d[a-z]?-)?\d{2}[a-z]?\b")
IMPLEMENTS = re.compile(r"Implements: ([^\n]*(?:\n[ \t]+[^\n]*)?)")
CITING_PACKAGES = (
    "data_acquisition",
    "siting_layers",
    "land_eligibility",
    "technical_potential",
    "lcoe_modeling",
    "fleet_risk",
    "supply_gap",
    "adaptive_expansion",
    "climate_evaluation",
    "results_synthesis",
)


def _cited() -> dict[str, set[str]]:
    by_package: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        package = path.relative_to(SRC).parts[0]
        for match in IMPLEMENTS.finditer(path.read_text(encoding="utf-8")):
            by_package.setdefault(package, set()).update(ITEM.findall(match.group(1)))
    return by_package


def test_every_item_a_docstring_cites_exists_in_the_methodology():
    text = (ROOT / "docs" / "METHODOLOGY.md").read_text(encoding="utf-8")
    cited = set().union(*_cited().values())
    # `V-<nn>` above V-08 names a numbered verification of the audit log, not an item of the methodology
    cited = {item for item in cited if not (item.startswith("V-") and int(item[2:4]) > 8)}
    missing = sorted(item for item in cited if item not in text)
    assert not missing, f"docstrings cite items that METHODOLOGY.md does not contain: {missing}"


def test_every_scientific_phase_package_cites_the_items_it_implements():
    by_package = _cited()
    silent = [package for package in CITING_PACKAGES if not by_package.get(package)]
    assert not silent, f"no `Implements:` citation in: {silent}"
