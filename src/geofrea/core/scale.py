"""The scale of a run: the size of the decision cell (M-F3-06, M-F4-04, V-07; D-F3-013).

The cell size is a parameter of the run. The default is the 0.05 degree cell of S-06 (`constants.CELL_DEG`, 5 x 5 pixels of the 0.01
degree analysis grid); the scale check of V-07 runs the same code on 0.1 degree cells (10 x 10 pixels). Nothing branches on the scale:
the functions that need the cell size read the active scale, and the only other consequence is how the files are named (A-08): every
data file, table and figure of a phase that depends on the cell size carries the suffix of the scale before its extension
(`scaled_name`: `__0p05`, `__0p1`), the summary of every phase carries it too (`summary_file_name`), and the manifest of a scale other
than the default one is `manifest<suffix>.json`, so a 0.1 degree run never overwrites a 0.05 degree result. The data files of the
pixel-level phases (F1 to F2b) and of `external_inputs` do not depend on the cell size and keep their names.

The active scale is process-wide state set once by the entry point (`use_scale`), the same way the data directory is read from the
environment (`core/paths.py`); it is not a hidden input of a computation, because every cell table carries the lattice it was built
on in its `row`, `col` and `cell_id`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from geofrea.core.constants import CELL_DEG, CELL_NESTING_PIXELS


class UnknownScaleError(ValueError):
    """The requested scale is not one of the registered ones (A-09)."""


@dataclass(frozen=True)
class CellScale:
    """One scale: the cell side as a multiple of the default cell.

    Args:
        scale_id: Name used in directory and file names, for example `0p1deg`.
        factor: Cell side in units of the default cell (1 for 0.05 degree, 2 for 0.1 degree).
    """

    scale_id: str
    factor: int

    @property
    def cell_deg(self) -> float:
        """Cell side, degrees (EPSG:4326)."""
        return CELL_DEG * self.factor

    @property
    def nesting_pixels(self) -> int:
        """Pixels of the analysis grid along one cell side."""
        return CELL_NESTING_PIXELS * self.factor

    @property
    def n_cols(self) -> int:
        """Columns of the global cell lattice."""
        return round(360.0 / self.cell_deg)

    @property
    def n_rows(self) -> int:
        """Rows of the global cell lattice."""
        return round(180.0 / self.cell_deg)

    @property
    def is_default(self) -> bool:
        return self is DEFAULT_SCALE or self == DEFAULT_SCALE


DEFAULT_SCALE = CellScale("0p05deg", 1)
SCALES: dict[str, CellScale] = {s.scale_id: s for s in (DEFAULT_SCALE, CellScale("0p1deg", 2))}

# The suffix of a file name at each scale (A-08); the scale id of the command line is another string.
SCALE_SUFFIX = {"0p05deg": "__0p05", "0p1deg": "__0p1"}
_SUFFIX_RE = re.compile(rf"(?:{'|'.join(SCALE_SUFFIX.values())})(?=(?:\.[^.]*)?$)")

# Phases whose output depends on the cell size: F3 onward, their maps and the overview (A-08).
SCALE_DEPENDENT_PHASES = frozenset(
    {
        "land_eligibility",
        "climate_forcing",
        "hazard_context",
        "climate_maps",
        "overview",
        "technical_potential",
        "potential_maps",
        "lcoe_modeling",
        "lcoe_maps",
        "external_validation",
    }
)

_active: CellScale = DEFAULT_SCALE


def other_scales() -> list[CellScale]:
    """The registered scales other than the active one (the scale check of V-07 for a reader of both)."""
    return [s for s in SCALES.values() if s != _active]


def get_scale(scale_id: str) -> CellScale:
    """The registered scale called `scale_id`.

    Raises:
        UnknownScaleError: not registered.
    """
    try:
        return SCALES[scale_id]
    except KeyError:
        raise UnknownScaleError(f"unknown scale {scale_id!r}; known: {sorted(SCALES)}") from None


def active_scale() -> CellScale:
    """The scale of the run in progress (the default one outside `use_scale`)."""
    return _active


@contextmanager
def use_scale(scale: str | CellScale) -> Iterator[CellScale]:
    """Run the body at `scale`; the previous scale is restored on exit.

    Implements: M-F3-06, V-07.
    """
    global _active
    chosen = get_scale(scale) if isinstance(scale, str) else scale
    previous, _active = _active, chosen
    try:
        yield chosen
    finally:
        _active = previous


def scaled_name(phase: str, filename: str) -> str:
    """The name of a file of `phase` at the active scale: the suffix of the scale before the last extension for a scale-dependent phase, the
    name unchanged for the others. The suffix comes after every other part of the name (`potential_wind__central__0p05.parquet`).

    Raises:
        ValueError: the name already carries the suffix of a scale.

    Implements: M-F3-06, V-07.
    """
    if phase not in SCALE_DEPENDENT_PHASES:
        return filename
    if _SUFFIX_RE.search(filename):
        raise ValueError(f"{filename!r} already carries the suffix of a scale")
    stem, dot, extension = filename.rpartition(".")
    suffix = SCALE_SUFFIX[_active.scale_id]
    return f"{stem}{suffix}.{extension}" if dot else f"{filename}{suffix}"


def unscaled_name(filename: str) -> str:
    """The name without the suffix of a registered scale; a name that has none is returned as it is."""
    return _SUFFIX_RE.sub("", filename, count=1)


def summary_file_name() -> str:
    """`summary<suffix>.json`, the summary of a phase at the active scale: every phase writes one, with the suffix of the scale also
    where its data do not depend on the cell size, so a run at another scale never overwrites the file a manifest hashes."""
    return f"summary{SCALE_SUFFIX[_active.scale_id]}.json"


def manifest_file_name(scale: CellScale | None = None) -> str:
    """The manifest of `scale` (default: the active one): `manifest.json` at the default scale, `manifest<suffix>.json` otherwise."""
    scale = _active if scale is None else scale
    return "manifest.json" if scale.is_default else f"manifest{SCALE_SUFFIX[scale.scale_id]}.json"
