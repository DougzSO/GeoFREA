"""The figure types of the phases that draw them (climate_maps, overview, potential_maps, lcoe_maps): one row per type, with the pattern of
the file name, the kind (`maps` or `figures`), the subfolder, the `figures` modes of `settings.yaml` (A-08) that write it and the artifact
keys of `main.py`.

`figure_target` is the only place that says in which folder a figure goes; every writer of these figures asks it, and a name that no row
describes is refused. The data files written beside the figures (`figures_index.json`, `potential_breaks_<tech>.json`) are not figures and
are not in the table.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name

ALL_COUNTRIES = "ALL"  # the code in the name of a figure that compares countries

# phase of the table -> phase whose `figures` folder holds its files
_FOLDER_PHASE = {
    "climate_maps": "climate_forcing",
    "overview": "overview",
    "potential_maps": "technical_potential",
    "lcoe_maps": "lcoe_modeling",
}

_ALL = ("all",)
_BOTH = ("summary", "all")
_ONE = "[^_]+"  # one field of a figure name (`mapstyle.figure_filename`)


class FigureTableError(ValueError):
    """A figure name that no row of the table describes, for that phase and country."""


@dataclass(frozen=True)
class FigureType:
    """One type of figure. `pattern` matches the file name after `<ISO3>_` and before `.png`; `keys` are artifact keys, with `{tech}` for a
    key per technology; `per_cell` marks the rows that need `absolute_maps.per_cell`."""

    row: int
    phase: str
    pattern: str
    kind: str
    modes: tuple[str, ...]
    sub: str = ""
    keys: tuple[str, ...] = ()
    per_cell: bool = False
    comparison: bool = False  # compares countries: `outputs/comparison/figures`


def _state_keys(kind: str) -> tuple[str, ...]:
    return (f"potential_capacity_density_{kind}_{{tech}}", f"potential_energy_density_{kind}_{{tech}}")


FIGURE_TYPES = (
    FigureType(1, "climate_maps", f"F4_climate-forcing_{_ONE}_{_ONE}", "maps", _BOTH),
    FigureType(2, "climate_maps", f"F4_climate-forcing-grid_{_ONE}", "maps", _BOTH),
    FigureType(3, "climate_maps", f"F4_forcing_{_ONE}_{_ONE}_{_ONE}", "maps", _ALL, sub="members"),
    FigureType(5, "overview", f"F2a_aligned-layers_{_ONE}", "maps", _BOTH),
    FigureType(6, "overview", "F2a_land-cover", "maps", _BOTH),
    FigureType(7, "overview", f"F3_land-eligibility_{_ONE}_central", "maps", _BOTH),
    FigureType(8, "overview", "F3_exclusion-contribution_central", "figures", _BOTH),
    FigureType(9, "overview", "F4_hazard-context", "maps", _BOTH),
    FigureType(10, "overview", f"F3_excluded-share_E[1-6]-{_ONE}_{_ONE}_central", "maps", _ALL, sub="layers"),
    FigureType(11, "overview", "F2b_distance_(?:grid|road)", "maps", _ALL, sub="layers"),
    FigureType(
        13, "potential_maps", f"F5_capacity-density_{_ONE}_central_ref", "maps", _BOTH,
        keys=("potential_capacity_density_{tech}",),
    ),
    FigureType(
        14, "potential_maps", f"F5_energy-density_{_ONE}_central_ref", "maps", _BOTH,
        keys=("potential_energy_density_{tech}",),
    ),
    FigureType(15, "potential_maps", f"F5_capacity-factor_{_ONE}_central_ref", "maps", _ALL),
    FigureType(
        16, "potential_maps", f"F5_(?:capacity|energy)-density_state_{_ONE}_land-scenarios_ref", "maps", _ALL,
        keys=_state_keys("state"),
    ),
    FigureType(
        17, "potential_maps", f"F5_(?:capacity|energy)-density_ranking_{_ONE}_land-scenarios_ref", "figures", _ALL,
        keys=_state_keys("ranking"),
    ),
    FigureType(
        19, "potential_maps", f"F5_supply-curve-(?:capacity|energy)_{_ONE}_land-scenarios_ref", "figures", _ALL,
        keys=("potential_supply_curve_capacity_{tech}", "potential_supply_curve_energy_{tech}"),
    ),
    FigureType(
        20, "potential_maps", f"F5_change-capacity-factor_{_ONE}_central_ssp-window", "maps", _ALL,
        keys=("potential_change_map_{tech}",),
    ),
    FigureType(21, "potential_maps", "F5_land-availability_land-scenarios_ref", "maps", _ALL, keys=("potential_land_range",)),
    FigureType(22, "potential_maps", "F5_change-energy_central_ssp-window", "figures", _ALL, keys=("potential_change_total",)),
    FigureType(
        24, "potential_maps", f"F5_(?:capacity|energy)-per-cell_{_ONE}_central_ref", "maps", _ALL,
        keys=("potential_capacity_cell_{tech}", "potential_energy_cell_{tech}"), per_cell=True,
    ),
    FigureType(
        25, "potential_maps", f"F5_(?:comparison|supply-curve-per-area)_{_ONE}_land-scenarios_ref", "figures", _ALL,
        comparison=True,
    ),
    FigureType(27, "lcoe_maps", f"F6_lcoe-nominal_{_ONE}_central_ref", "maps", _BOTH),
    FigureType(28, "lcoe_maps", f"F6_lcoe-(?:p10|p50|p90)_{_ONE}_central_ref", "maps", _ALL),
    FigureType(29, "lcoe_maps", f"F6_lcoe-nominal_{_ONE}_(?!central_){_ONE}_{_ONE}", "maps", _ALL),
    FigureType(30, "lcoe_maps", f"F6_supply-curve_{_ONE}_central_ref", "figures", _ALL),
)  # fmt: skip


def matching_types(name: str) -> list[FigureType]:
    """The rows whose pattern the file name follows; a comparison row takes only the code `ALL`, every other row only a country."""
    return [
        t
        for t in FIGURE_TYPES
        if re.fullmatch(rf"[A-Z]{{3}}_{t.pattern}\.png", name)
        and name.startswith(f"{ALL_COUNTRIES}_") == t.comparison
    ]


def figure_type(phase: str, name: str) -> FigureType:
    """The row of a figure of `phase`.

    Raises:
        FigureTableError: no row, or more than one, of that phase describes the name.
    """
    found = [t for t in matching_types(name) if t.phase == phase]
    if len(found) != 1:
        raise FigureTableError(f"{name!r} has {len(found)} rows of phase {phase!r} in the figure table")
    return found[0]


def figure_target(iso: str, phase: str, name: str, base: Path | None = None) -> Path:
    """The folder of the figure `name` of `phase` and of the country `iso` (`ALL` for a comparison). With `base`, the folder the caller
    writes to, the subfolder of the row goes under it.

    Raises:
        FigureTableError: the name is outside the table, or is not of the country `iso`.
    """
    row = figure_type(phase, name)
    if not name.startswith(f"{iso}_"):
        raise FigureTableError(f"{name!r} is not a figure of {iso!r}")
    if base is None:
        if row.comparison:
            base = core_paths.outputs_dir() / "comparison" / "figures"
        else:
            base = core_paths.output_dir(iso, _FOLDER_PHASE[phase], "figures")
    return Path(base) / row.sub


def figure_path(iso: str, phase: str, name: str, base: Path | None = None) -> Path:
    """The file of the figure `name` of `phase`: the folder of `figure_target` and the name with the suffix of the scale (`core.scale`).

    Raises:
        FigureTableError: as `figure_target`.
    """
    return figure_target(iso, phase, name, base) / scaled_name(phase, name)


def artifact_keys(phase: str, technologies: Sequence[str], figures_mode: str, per_cell: bool = False) -> set[str]:
    """The artifact keys of the figures that `phase` registers: in the mode `all` only."""
    if figures_mode != "all":
        return set()
    return {
        key.format(tech=tech)
        for row in FIGURE_TYPES
        if row.phase == phase and (per_cell or not row.per_cell)
        for key in row.keys
        for tech in technologies
    }
