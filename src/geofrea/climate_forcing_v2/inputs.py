"""Select the files of one (country, model, ssp, variable, window) from the acquisition manifest."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

from geofrea.climate_acquisition.manifest import Manifest

from .contracts import Window


class SelectionError(ValueError):
    pass


def select_files(manifest: Manifest, root: Path, *, country: str, model: str, scenario: str, variable: str, window: Window) -> list[Path]:
    """Intact files of the series whose period overlaps `window`; the blocks must cover it with no gap and no overlap."""
    found = []
    for rel, e in sorted(manifest.entries.items()):
        if (e["country"], e["gcm"], e["scenario"], e["variable"]) == (country, model, scenario, variable) and e.get("ghm") is None:
            a, b = e["period"]
            if a <= window.end and b >= window.start:
                if not manifest.is_intact(rel):
                    raise SelectionError(f"{rel} is registered but not intact")
                found.append((a, b, root / rel))
    if not found:
        raise SelectionError(f"no file for {country}/{model}/{scenario}/{variable} in {window.start}-{window.end}")
    found.sort()
    for (_, b1, _), (a2, _, _) in pairwise(found):
        if a2 != b1 + 1:
            raise SelectionError(f"blocks overlap or leave a gap between {b1} and {a2}")
    if found[0][0] > window.start or found[-1][1] < window.end:
        raise SelectionError(f"blocks {found[0][0]}-{found[-1][1]} do not cover {window.start}-{window.end}")
    return [p for _, _, p in found]