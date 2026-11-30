"""F5 technical_potential end to end for one country: capacity, capacity factor and energy per cell, member and land scenario.

Reads, per technology and land scenario, `candidates_<tech>__<scenario>.parquet` (F3), and `forcing.parquet`,
`forcing_masked.parquet` and `members.yaml` (F4); writes under `outputs/<ISO3>/technical_potential/data/`:

  - `potential_<tech>__<scenario>.parquet`: `cell_id`, `member`, `P_MW`, `CF`, `E_MWh` (M-F5-06); a cell-member declared
    masked (M-F4-07) has no row;
  - `potential_aggregates_<tech>.parquet`: one row per scenario and member, all-present and like-for-like series (D-F5-006);
  - `class_flag_<tech>__<scenario>.parquet` (a technology with a design-class flag): `cell_id`, `v_ave_ms`, `exceeds_class`.
  - `ensemble_<tech>__<scenario>.parquet`: `cell_id`, `n_members`, `n_expected`, `incomplete_ensemble` (OQ-069, D-F5-041): the members each cell has;
    a cell with fewer than expected stays in the tables with the members it has and is flagged.

Nothing is computed before every input is checked: the parameters, curves and registry rules the technologies need (a missing
one raises `MissingParameterError` listing all of them), and for each scenario the forcing contract
(`assert_forcing_usable`, M-F4-07). See docs/phases/F5_technical_potential.md D-F5-001 to D-F5-016.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict

from geofrea.climate_forcing.forcing import ForcingContractError, assert_forcing_usable
from geofrea.climate_forcing.members import REFERENCE_MEMBER_ID, load_ensemble, required_channels
from geofrea.config_models.audit import AuditConfig
from geofrea.config_models.land_availability import (
    ELEVATION_COLUMN,
    elevation_sensitivity_m,
    load_land_availability,
)
from geofrea.core import paths as core_paths
from geofrea.core.config_schemas import TechnologiesFile, TechnologyConfig
from geofrea.core.constants import HOURS_PER_DAY, HOURS_PER_YEAR, ISA_T0_K, RHO0_KG_M3
from geofrea.core.scale import scaled_name
from geofrea.core.schemas import CountryParams
from geofrea.core.tables import TableWriter, write_table
from geofrea.land_eligibility.cells import eligible_fraction_file
from geofrea.land_eligibility.scenarios import LAND_SCENARIOS
from geofrea.siting_layers.sanity import CountryGeometry, load_country_geometry
from geofrea.technical_potential.aggregates import aggregate_scenario
from geofrea.technical_potential.capacity import annual_energy_mwh, capacity_mw
from geofrea.technical_potential.cf_models import (
    CfModel,
    CfModelError,
    CfSettings,
    MissingParameterError,
    PreparedCf,
    get_cf_model,
)
from geofrea.technical_potential.density_check import (
    RATIO_HIGH,
    RATIO_LOW,
    isa_density_ratio,
    outside_isa_check,
)
from geofrea.technical_potential.input_ranges import (
    DISTANCE_COLUMNS,
    InputRange,
    resolve_input_ranges,
    validate_candidates,
    warn_unranged,
)
from geofrea.technical_potential.pixel_inputs import read_cell_pixels
from geofrea.technical_potential.power_curve import (
    PowerCurve,
    assert_curve_usable,
    curve_file_sha256,
    curve_path,
    load_power_curve,
)
from geofrea.technical_potential.table_schemas import (
    CLASS_FLAG_TABLE_SCHEMA_VERSION,
    ENSEMBLE_TABLE_SCHEMA_VERSION,
    POTENTIAL_TABLE_SCHEMA_VERSION,
    ClassFlagRow,
    EnsembleRow,
    PotentialAggregateRow,
    PotentialRow,
)
from geofrea.technical_potential.weibull_report import weibull_distribution_report

logger = logging.getLogger("geofrea.technical_potential.pipeline")

INTEGRATION_METHOD = "exact_piecewise_linear_regularized_incomplete_gamma"  # D-F5-001
PROVENANCE_KEY = "geofrea_potential_provenance"
# parameters every technology needs (M-F5-01), on top of the ones its CF model reads
CAPACITY_PARAMETER_KEYS = ("luf", "power_density_mw_per_km2")
# the capacity parameters that are paired with the land scenarios and not sampled (U-06): their value per scenario is `scenario_values`
SCENARIO_PARAMETER_KEYS = CAPACITY_PARAMETER_KEYS
# rows of a Parquet row group in pyarrow's `write_table` (its default `row_group_size`, 1024 * 1024)
ROW_GROUP_ROWS = 1024 * 1024


class ScenarioPotential(BaseModel):
    """One land scenario of one technology: its table and totals of the reference member."""

    model_config = ConfigDict(extra="forbid")

    scenario: str
    path: Path
    n_rows: int
    n_candidate_cells: int
    n_absent_cell_members: int
    p_gw_reference: float
    e_twh_reference: float
    luf: float
    power_density_mw_per_km2: float
    ensemble_path: Path | None = None  # the cells with their members and the flag `incomplete_ensemble` (OQ-069, D-F5-041)
    n_incomplete_ensemble_cells: int = 0
    p_gw_incomplete_ensemble: float = 0.0  # capacity of those cells (GW)
    e_twh_incomplete_ensemble_m0: float = 0.0  # their energy in the reference member (TWh/yr)
    class_flag_path: Path | None = None
    p_gw_class_flag: float | None = (
        None  # capacity in the flagged cells (potential beyond the design class of the turbine)
    )
    n_density_outside_isa_check: int | None = (
        None  # candidate cells with rho_ref / rho_ISA(z + h) outside [0.90, 1.10] (reported only)
    )
    density_ratio_isa_min: float | None = None
    density_ratio_isa_max: float | None = None


class TechPotential(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technology: str
    cf_model: str
    parameters: dict[str, float]
    curve_sha256: dict[str, str]
    scenarios: dict[str, ScenarioPotential]
    aggregates: Path
    weibull_distribution: Path | None = (
        None  # information: P1, P50, P99, counts of k below 1 and above 4 (OQ-053 closed)
    )


class PotentialSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_code: str
    technologies: dict[str, TechPotential]


@dataclass(frozen=True)
class ResolvedTechnology:
    """A technology whose parameters, curves and rules were all found: ready to compute."""

    technology: str
    cf_model_name: str
    model: CfModel
    settings: CfSettings
    parameters: Mapping[str, float]
    scenario_parameters: Mapping[
        str, Mapping[str, float]
    ]  # key -> land scenario -> value (LUF, power density)
    curve_sha256: Mapping[str, str]


CENTRAL_SCENARIO = LAND_SCENARIOS[0]


@dataclass(frozen=True)
class WindInputFlags:
    """Per candidate cell, the data-quality marks of the wind inputs (report only: nothing is removed or changed)."""

    density_ratio: np.ndarray  # rho_ref / rho_ISA(z + h) (M-F5-03)
    density_outside: np.ndarray  # that ratio outside [0.90, 1.10]


def _wind_input_flags(
    iso: str,
    tech: str,
    scenario: str,
    frame: pd.DataFrame,
    prepared: PreparedCf,
    hub_height_m: float | None,
    input_ranges: Mapping[str, InputRange],
) -> WindInputFlags | None:
    """The wind input marks of a candidate table, or None for a technology without a hub height; logs the counts as information."""
    if hub_height_m is None or prepared.rho_ref is None:
        return None
    hub = float(hub_height_m)
    if ELEVATION_COLUMN not in frame.columns:
        raise CfModelError(
            f"{tech}: the density consistency check needs {ELEVATION_COLUMN} in the candidate table"
        )
    ratio = isa_density_ratio(
        prepared.rho_ref, frame[ELEVATION_COLUMN].to_numpy(dtype="float64"), hub
    )
    outside = outside_isa_check(ratio)
    logger.info(
        "%s %s [%s]: of %d candidate cells, %d with rho_ref / rho_ISA(z + %g m) outside [%.2f, %.2f] (range %.3f to %.3f; reported only)",
        iso,
        tech,
        scenario,
        len(frame),
        int(outside.sum()),
        float(hub),
        RATIO_LOW,
        RATIO_HIGH,
        float(np.nanmin(ratio)),
        float(np.nanmax(ratio)),
    )
    return WindInputFlags(ratio, outside)


def elevation_sensitivity_scenario(elevation_m: float) -> str:
    """The label of the aggregate rows computed without the cells above `elevation_m` (OQ-058), for example `central__below_3000m`."""
    return f"{CENTRAL_SCENARIO}__below_{elevation_m:.0f}m"


def potential_dir(iso: str) -> Path:
    path = core_paths.output_dir(iso, "technical_potential", "data")
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_technology(
    iso: str,
    technology: str,
    tech_cfg: TechnologyConfig,
    tech_params: object,
    curves_dir: Path,
    production: bool,
    wind_cf_integral: str = "exact",
) -> ResolvedTechnology:
    """Check every input of a technology and gather them; raise `MissingParameterError` listing what is absent.

    Implements: M-F5-01, M-F5-02, M-F5-03.

    Args:
        iso: Country code.
        technology: Technology key of the registry.
        tech_cfg: Its registry entry.
        tech_params: Its parameters in `parameters.json` for the country (attributes are `VerifiedValue`).
        curves_dir: Directory of the power-curve files.
        production: A production run refuses a synthetic curve.
        wind_cf_integral: `table` or `exact` (settings.yaml `technical_potential.wind_cf_integral`, D-F5-039); read by the wind model only.

    Raises:
        MissingParameterError: a required parameter has no value, or the curves or the class rule are absent.
        CfModelError: the registry is inconsistent (unknown model, a parameter the model reads is not declared required).
        PowerCurveError: a curve file is invalid, or its class differs from the registry mapping.
    """
    model = get_cf_model(tech_cfg.cf_model)
    needed = (*CAPACITY_PARAMETER_KEYS, *model.parameter_keys)
    undeclared = [k for k in needed if k not in tech_cfg.required_parameters]
    if undeclared:
        raise CfModelError(
            f"registry entry {technology!r}: model {tech_cfg.cf_model!r} reads {undeclared}, "
            "which are not in required_parameters"
        )
    missing: list[str] = []
    values: dict[str, float] = {}
    by_scenario: dict[str, dict[str, float]] = {}
    for key in dict.fromkeys(needed):  # the registry also lists F6 inputs, which F5 does not read
        entry = getattr(tech_params, key, None)
        if entry is None:
            missing.append(f"{key} (no entry in parameters.json)")
        elif entry.value is None:
            missing.append(f"{key} ({entry.status or 'no value'})")
        else:
            values[key] = float(entry.value)
            if key in SCENARIO_PARAMETER_KEYS:
                by_scenario[key] = {
                    scenario: (
                        float(entry.value)
                        if entry.scenario_values is None
                        else entry.scenario_values.for_scenario(scenario)
                    )
                    for scenario in LAND_SCENARIOS
                }

    curve: PowerCurve | None = None
    hashes: dict[str, str] = {}
    if model.needs_curves:
        if not Path(curves_dir).is_dir():
            missing.append(
                f"turbine curve directory config/turbines/ ({Path(curves_dir)}) does not exist"
            )
        if tech_cfg.power_curve is None:
            missing.append("power_curve (technologies.yaml names no reference turbine curve)")
        else:
            path = curve_path(curves_dir, tech_cfg.power_curve)
            if path is None:
                missing.append(f"turbine curve file {tech_cfg.power_curve}.csv in {curves_dir}")
            else:
                curve = load_power_curve(path)
                assert_curve_usable(curve, production)
                hashes[tech_cfg.power_curve] = curve_file_sha256(path)
    if missing:
        raise MissingParameterError(iso, technology, missing)
    return ResolvedTechnology(
        technology=technology,
        cf_model_name=tech_cfg.cf_model,
        model=model,
        settings=CfSettings(
            parameters=values,
            curve=curve,
            class_flag=tech_cfg.class_flag,
            resource_layers=tuple(tech_cfg.resource_layers),
            rho0=RHO0_KG_M3,
            t_star_k=ISA_T0_K,
            hours_per_day=HOURS_PER_DAY,
            wind_cf_integral=wind_cf_integral,
        ),
        parameters=values,
        scenario_parameters=by_scenario,
        curve_sha256=hashes,
    )


def _check_cf(cf: np.ndarray, member: str, cell_ids: np.ndarray) -> None:
    bad = ~np.isfinite(cf) | (cf < 0.0) | (cf > 1.0)
    if bad.any():
        raise CfModelError(
            f"{int(bad.sum())} capacity factors outside [0, 1] or not finite in member {member} "
            f"(e.g. cell {int(cell_ids[bad][0])}: {cf[bad][0]}); V-03"
        )


def _provenance(
    resolved: ResolvedTechnology,
    scenario: str,
    absent_by_member: Mapping[str, int],
    production: bool,
) -> dict[str, str]:
    payload = {
        "technology": resolved.technology,
        "scenario": scenario,
        "cf_model": resolved.cf_model_name,
        "parameters": dict(resolved.parameters),
        "scenario_parameters": {k: v[scenario] for k, v in resolved.scenario_parameters.items()},
        "curve_sha256": dict(resolved.curve_sha256),
        "rho0_kg_m3": (
            RHO0_KG_M3
            if resolved.settings.curve is None
            or resolved.settings.curve.reference_density_kg_m3 is None
            else resolved.settings.curve.reference_density_kg_m3
        ),
        "t_star_k": ISA_T0_K,
        "hours_per_year": HOURS_PER_YEAR,
        "integration": INTEGRATION_METHOD,
        "cf_aggregation": resolved.model.aggregation,
        "wind_cf_integral": resolved.settings.wind_cf_integral if resolved.model.aggregation == "pixel" else None,
        "c2_applied": False,
        "production": production,
        "absent_cell_members": {m: n for m, n in absent_by_member.items() if n},
    }
    return {PROVENANCE_KEY: json.dumps(payload, sort_keys=True)}


def _empty_potential_table(members: Sequence[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "cell_id": pd.Series(dtype="int64"),
            "member": pd.Categorical([], categories=list(members)),
            "P_MW": pd.Series(dtype="float64"),
            "CF": pd.Series(dtype="float64"),
            "E_MWh": pd.Series(dtype="float64"),
        }
    )


def _write_potential_in_blocks(
    pieces: list[pd.DataFrame], path: Path, members: Sequence[str], *, extra_metadata: dict[str, str]
) -> int:
    """Write the pieces (one per member, in member order) as one potential table, without the concatenated copy; return the rows written.

    The file is the one `write_table` gives for `pd.concat(pieces, ignore_index=True)`: the same rows in the same order and the same row groups
    (pyarrow's default of `ROW_GROUP_ROWS` rows, so the writer is fed in blocks of exactly that many rows, the last one shorter). The pieces are
    taken off the list as they are consumed, so the memory holds the pieces not yet written and one block, not all the pieces and their
    concatenation (COMMAND 126; byte equality in `tests/unit/test_f5_memory_equivalence.py`). A table without rows goes through `write_table`.
    """
    if not pieces:
        write_table(
            _empty_potential_table(members),
            path,
            schema_version=POTENTIAL_TABLE_SCHEMA_VERSION,
            row_model=PotentialRow,
            compression="zstd",
            extra_metadata=extra_metadata,
        )
        return 0
    with TableWriter(
        path,
        schema_version=POTENTIAL_TABLE_SCHEMA_VERSION,
        row_model=PotentialRow,
        compression="zstd",
        extra_metadata=extra_metadata,
    ) as writer:
        pending: list[pd.DataFrame] = []
        pending_rows = 0
        while pieces:
            piece = pieces.pop(0)
            pending.append(piece)
            pending_rows += len(piece)
            del piece
            if pending_rows < ROW_GROUP_ROWS:
                continue
            block = pd.concat(pending, ignore_index=True)
            pending.clear()
            while len(block) >= ROW_GROUP_ROWS:
                writer.write(block.iloc[:ROW_GROUP_ROWS])
                block = block.iloc[ROW_GROUP_ROWS:]
            if len(block):
                pending.append(block.reset_index(drop=True))
            pending_rows = len(block)
            del block
        if pending:
            writer.write(pd.concat(pending, ignore_index=True))
        return writer.n_rows


def _has_string_member_codes(forcing: pd.DataFrame, members: Sequence[str]) -> bool:
    """The `member` column is a categorical of unique strings with no missing value, and `members` has no repeated name (COMMAND 127, item c).

    Then the members can be read from the integer codes, and `forcing["member"].astype(str)` (a string per row, about 1 GB of transient for
    10.6 M rows) is never made. Any other column (strings, a missing member, categories that are not strings) takes the old path.
    """
    column = forcing["member"]
    if not isinstance(column.dtype, pd.CategoricalDtype):
        return False
    categories = column.cat.categories
    return (
        bool(pd.api.types.is_string_dtype(categories))
        and bool(categories.is_unique)
        and not bool((column.cat.codes < 0).any())
        and len(set(members)) == len(members)
    )


def _members_in_use(forcing: pd.DataFrame) -> list[str]:
    """The member names that have at least one row, as strings."""
    column = forcing["member"]
    if isinstance(column.dtype, pd.CategoricalDtype) and not column.cat.codes.lt(0).any():
        used = np.unique(column.cat.codes.to_numpy())
        return [str(column.cat.categories[i]) for i in used]
    return [str(m) for m in pd.unique(column)]


def _assert_usable_by_member(
    forcing: pd.DataFrame,
    masked: pd.DataFrame,
    cell_ids: np.ndarray,
    members: list[str],
    wind_valid_range: tuple[float, float],
    channels: tuple[str, ...],
) -> None:
    """`assert_forcing_usable` on one member at a time, so the guard never turns the whole `member` column into strings.

    Every check of the guard is a condition on the rows of one (cell, member), and the number of cell-members it expects is the sum over the
    members, so the guard passes on the whole forcing exactly when it passes on each member. If a member fails, the guard is called again on
    the whole forcing with the member as a string, as before, so the error raised is the one of the unchanged code (message and counts).
    `climate_forcing/forcing.py` is not changed.
    """
    codes = forcing["member"].cat.codes.to_numpy()
    categories = forcing["member"].cat.categories
    index = {str(name): i for i, name in enumerate(categories)}
    try:
        for member in members:
            if member in index:
                view = forcing[codes == index[member]]
            else:
                view = forcing.iloc[:0]
            assert_forcing_usable(view, masked, cell_ids, [member], wind_valid_range, channels)
    except ForcingContractError:
        whole = forcing.assign(member=forcing["member"].astype(str))
        assert_forcing_usable(whole, masked, cell_ids, members, wind_valid_range, channels)
        raise  # the whole forcing passes although a member failed: cannot happen; do not hide it


def _forcing_by_member(forcing: pd.DataFrame, coded: bool) -> dict[str, pd.DataFrame]:
    """The factor table of every member, indexed by `cell_id`, in the order the members first appear in the forcing.

    With `coded` the groups are cut by the integer codes of the categorical and their `member` column is not kept (nothing reads it).
    """
    by_member: dict[str, pd.DataFrame] = {}
    if not coded:
        for member, group in forcing.groupby("member", sort=False):
            if group["cell_id"].duplicated().any():
                raise CfModelError(f"forcing.parquet: duplicated cell_id in member {member}")
            by_member[str(member)] = group.set_index("cell_id")
        return by_member
    codes = forcing["member"].cat.codes.to_numpy()
    categories = forcing["member"].cat.categories
    present, first = np.unique(codes, return_index=True)
    for code in present[np.argsort(first, kind="stable")]:
        member = categories[code]
        group = forcing[codes == code].drop(columns="member")
        if group["cell_id"].duplicated().any():
            raise CfModelError(f"forcing.parquet: duplicated cell_id in member {member}")
        by_member[str(member)] = group.set_index("cell_id")
    return by_member


def build_technology_potential(
    iso: str,
    resolved: ResolvedTechnology,
    *,
    candidates_paths: Mapping[str, Path],
    forcing_path: Path,
    forcing_masked_path: Path,
    members: Sequence[str],
    wind_valid_range: tuple[float, float],
    out_dir: Path,
    input_ranges: Mapping[str, InputRange],
    production: bool = False,
    member_channels: Mapping[str, Mapping[str, bool]] | None = None,
    elevation_sensitivity_m: float | None = None,
    eligibility_dir: Path | None = None,
    siting_dir: Path | None = None,
    tables_dir: Path | None = None,
) -> TechPotential:
    """Tables and aggregates of one technology for the given land scenarios.

    Implements: M-F5-01 to M-F5-06, M-F4-07.

    The members of the technology are those whose `members.yaml` channels include the ones its capacity-factor model reads (`member_channels`;
    a member that declares no entry carries every channel). A member without the channel is absent by declaration, not masked (M-F4-06), and
    a technology that does not read the wind ratio keeps a cell-member whose wind ratio is masked.

    A model with `aggregation == "pixel"` (wind, D-F5-038) reads the pixel eligible fraction of each scenario from `eligibility_dir` and the
    resource rasters from `siting_dir`, and the capacity factor of a cell is the eligible-area-weighted mean of its pixel capacity factors.

    Raises:
        InputRangeError: a resource or distance value of a candidate cell is outside its sanity range (V-04); raised before any output.
        ForcingContractError: a candidate cell-member is neither in the forcing nor declared masked, or a factor is out of range.
        CfModelError: a capacity factor outside [0, 1], or a forcing member not listed in `members.yaml`.
    """
    tech = resolved.technology
    if REFERENCE_MEMBER_ID not in members:
        raise CfModelError(f"the member list has no reference member {REFERENCE_MEMBER_ID!r}")
    channels = required_channels(resolved.cf_model_name)
    all_members = list(members)
    members = [
        m
        for m in all_members
        if all((member_channels or {}).get(m, {}).get(c, True) for c in channels)
    ]
    uses_wind = "resource_wind" in channels
    forcing = pd.read_parquet(forcing_path)
    masked = pd.read_parquet(forcing_masked_path)
    coded = _has_string_member_codes(forcing, members)
    if not coded:
        forcing["member"] = forcing["member"].astype(str)
    unknown = sorted(set(_members_in_use(forcing)) - set(all_members))
    if unknown:
        raise CfModelError(f"forcing.parquet has members not listed in members.yaml: {unknown}")

    candidates: dict[str, pd.DataFrame] = {}
    warn_unranged(iso, tech, input_ranges)
    for scenario, path in candidates_paths.items():
        frame = pd.read_parquet(path).sort_values("cell_id", ignore_index=True)
        if frame["cell_id"].duplicated().any():
            raise CfModelError(f"{path.name}: duplicated cell_id")
        validate_candidates(iso, tech, scenario, frame, input_ranges)
        # the forcing guard comes first: nothing is computed on a forcing that breaks the contract (M-F4-07)
        if coded:
            _assert_usable_by_member(
                forcing, masked, frame["cell_id"].to_numpy(), list(members), wind_valid_range, channels
            )
        else:
            assert_forcing_usable(
                forcing,
                masked,
                frame["cell_id"].to_numpy(),
                list(members),
                wind_valid_range,
                channels,
            )
        candidates[scenario] = frame

    by_member = _forcing_by_member(forcing, coded)
    del forcing

    scenario_results: dict[str, ScenarioPotential] = {}
    aggregate_frames: list[pd.DataFrame] = []
    for scenario, frame in candidates.items():
        cell_ids = frame["cell_id"].to_numpy()
        area = frame["eligible_area_km2"].to_numpy(dtype="float64")
        luf = resolved.scenario_parameters["luf"][scenario]
        power_density = resolved.scenario_parameters["power_density_mw_per_km2"][scenario]
        p_mw = capacity_mw(area, luf, power_density)
        if resolved.model.aggregation == "pixel":
            if eligibility_dir is None or siting_dir is None:
                raise CfModelError(
                    f"the {resolved.cf_model_name!r} model is evaluated per pixel: the directories of the pixel fractions (F3) and of the "
                    "resource rasters (F2b) are required"
                )
            pixels = read_cell_pixels(
                frame,
                Path(eligibility_dir) / eligible_fraction_file(tech, scenario),
                {
                    name: Path(siting_dir) / f"{name}.tif"
                    for name in resolved.settings.resource_layers
                },
            )
            prepared = resolved.model.prepare_pixels(frame, resolved.settings, pixels)
            del pixels
        else:
            prepared = resolved.model.prepare(frame, resolved.settings)
        qc = _wind_input_flags(
            iso,
            tech,
            scenario,
            frame,
            prepared,
            resolved.parameters.get("hub_height_m"),
            input_ranges,
        )
        energy_by_member: dict[str, np.ndarray] = {}
        absent_by_member: dict[str, int] = {}
        n_present = np.zeros(len(frame), dtype="int64")  # the members that have a row for each cell
        pieces: list[pd.DataFrame] = []
        for member in members:
            energy = np.full(len(frame), np.nan)
            factors = by_member.get(member)
            if factors is None:
                position = np.full(len(frame), -1)
            else:
                position = factors.index.get_indexer(cell_ids)
            rows = np.flatnonzero(position >= 0)
            if len(rows):
                taken = factors.iloc[position[rows]]
                if uses_wind:  # a masked wind ratio (NaN, declared in forcing_masked.parquet) is an absent cell-member for wind only
                    present = np.isfinite(taken["delta_wind"].to_numpy(dtype="float64"))
                    rows, taken = rows[present], taken[present]
            if len(rows):
                cf = prepared.member(
                    rows,
                    taken["delta_rsds"].to_numpy(dtype="float64"),
                    taken["dT"].to_numpy(dtype="float64"),
                    taken["delta_wind"].to_numpy(dtype="float64"),
                )
                _check_cf(cf, member, cell_ids[rows])
                e_mwh = annual_energy_mwh(p_mw[rows], cf, HOURS_PER_YEAR)
                energy[rows] = e_mwh
                pieces.append(
                    pd.DataFrame(
                        {
                            "cell_id": cell_ids[rows].astype("int64"),
                            "member": pd.Categorical(
                                [member] * len(rows), categories=list(members)
                            ),
                            "P_MW": p_mw[rows],
                            "CF": cf,
                            "E_MWh": e_mwh,
                        }
                    )
                )
            energy_by_member[member] = energy
            absent_by_member[member] = int(len(frame) - len(rows))
            n_present[rows] += 1
        if not pieces:  # a scenario without candidate cells has no rows: zero potential, written as an empty table
            logger.warning(
                "%s %s [%s]: no candidate cells, the potential is zero", iso, tech, scenario
            )
        path = Path(out_dir) / scaled_name("technical_potential", f"potential_{tech}__{scenario}.parquet")
        n_rows = _write_potential_in_blocks(
            pieces,
            path,
            members,
            extra_metadata=_provenance(resolved, scenario, absent_by_member, production),
        )
        incomplete = n_present < len(members)
        ensemble_path = Path(out_dir) / scaled_name("technical_potential", f"ensemble_{tech}__{scenario}.parquet")
        write_table(
            pd.DataFrame(
                {
                    "cell_id": cell_ids.astype("int64"),
                    "n_members": n_present,
                    "n_expected": np.full(len(frame), len(members), dtype="int64"),
                    "incomplete_ensemble": incomplete,
                }
            ),
            ensemble_path,
            schema_version=ENSEMBLE_TABLE_SCHEMA_VERSION,
            row_model=EnsembleRow,
            compression="zstd",
        )
        e_m0 = energy_by_member[REFERENCE_MEMBER_ID]
        p_incomplete_gw = float(p_mw[incomplete].sum()) / 1e3
        e_incomplete_twh = float(np.nansum(e_m0[incomplete])) / 1e6
        if incomplete.any():
            logger.info(
                "%s %s [%s]: %d of %d candidate cells have an incomplete ensemble (fewer than %d members): %.3f GW and %.3f TWh at m0; flagged in %s, kept in F5 and F6, not analysed in F7 (OQ-069)",
                iso,
                tech,
                scenario,
                int(incomplete.sum()),
                len(frame),
                len(members),
                p_incomplete_gw,
                e_incomplete_twh,
                ensemble_path.name,
            )
        flag_path: Path | None = None
        p_gw_flag: float | None = None
        if prepared.class_flag is not None and qc is not None:
            flag_path = Path(out_dir) / scaled_name("technical_potential", f"class_flag_{tech}__{scenario}.parquet")
            write_table(
                pd.DataFrame(
                    {
                        "cell_id": cell_ids.astype("int64"),
                        "v_ave_ms": prepared.v_ave_ms,
                        "exceeds_class": prepared.class_flag,
                        "density_ratio_isa": qc.density_ratio,
                        "density_outside_isa_check": qc.density_outside,
                    }
                ),
                flag_path,
                schema_version=CLASS_FLAG_TABLE_SCHEMA_VERSION,
                row_model=ClassFlagRow,
                compression="zstd",
            )
            p_gw_flag = float(p_mw[prepared.class_flag].sum()) / 1e3
        aggregate = aggregate_scenario(
            scenario,
            list(members),
            p_mw,
            area,
            energy_by_member,
            REFERENCE_MEMBER_ID,
            HOURS_PER_YEAR,
        )
        aggregate_frames.append(aggregate)
        if (
            scenario == CENTRAL_SCENARIO
            and elevation_sensitivity_m is not None
            and ELEVATION_COLUMN in frame.columns
        ):
            # OQ-058: the totals again without the cells above the sensitivity altitude, as extra rows of the aggregates (not a land scenario)
            keep = frame[ELEVATION_COLUMN].to_numpy(dtype="float64") <= elevation_sensitivity_m
            aggregate_frames.append(
                aggregate_scenario(
                    elevation_sensitivity_scenario(elevation_sensitivity_m),
                    list(members),
                    p_mw[keep],
                    area[keep],
                    {m: e[keep] for m, e in energy_by_member.items()},
                    REFERENCE_MEMBER_ID,
                    HOURS_PER_YEAR,
                )
            )
        ref = aggregate[aggregate["member"] == REFERENCE_MEMBER_ID].iloc[0]
        scenario_results[scenario] = ScenarioPotential(
            scenario=scenario,
            path=path,
            n_rows=n_rows,
            n_candidate_cells=len(frame),
            n_absent_cell_members=int(sum(absent_by_member.values())),
            p_gw_reference=float(ref["P_GW"]),
            e_twh_reference=float(ref["E_TWh"]),
            luf=luf,
            power_density_mw_per_km2=power_density,
            ensemble_path=ensemble_path,
            n_incomplete_ensemble_cells=int(incomplete.sum()),
            p_gw_incomplete_ensemble=p_incomplete_gw,
            e_twh_incomplete_ensemble_m0=e_incomplete_twh,
            class_flag_path=flag_path,
            p_gw_class_flag=p_gw_flag,
            n_density_outside_isa_check=None if qc is None else int(qc.density_outside.sum()),
            density_ratio_isa_min=None if qc is None else float(np.nanmin(qc.density_ratio)),
            density_ratio_isa_max=None if qc is None else float(np.nanmax(qc.density_ratio)),
        )
        logger.info(
            "%s %s [%s]: %d cells x %d members, %d rows, %d absent cell-members, %.3f GW and %.3f TWh at m0",
            iso,
            tech,
            scenario,
            len(frame),
            len(members),
            n_rows,
            sum(absent_by_member.values()),
            ref["P_GW"],
            ref["E_TWh"],
        )
        # what this scenario held is released before the next scenario reads its pixels (COMMAND 126): the pieces, the prepared pixel
        # arrays and the per-member energies were all alive during the next read_cell_pixels
        del pieces, prepared, energy_by_member, qc, aggregate, p_mw, area, cell_ids
        factors = taken = position = rows = cf = e_mwh = energy = None
    weibull_path: Path | None = None
    report = weibull_distribution_report(candidates[CENTRAL_SCENARIO])
    if len(report):
        name = scaled_name("technical_potential", f"weibull_distribution_{tech}.csv")
        weibull_path = Path(tables_dir or core_paths.output_dir(iso, "technical_potential", "tables")) / name
        weibull_path.parent.mkdir(parents=True, exist_ok=True)
        report.to_csv(weibull_path, index=False)
        logger.info(
            "%s %s: Weibull distribution of the central candidates written to %s (information): %s",
            iso,
            tech,
            weibull_path.name,
            "; ".join(
                f"{r.variable} {r.height_m} m: P1 {r.p1:.2f}, P50 {r.p50:.2f}, P99 {r.p99:.2f}"
                + (f", k<1 {r.n_k_below_1}, k>4 {r.n_k_above_4}" if r.variable == "k" else "")
                for r in report.itertuples()
            ),
        )
    aggregates_path = Path(out_dir) / scaled_name("technical_potential", f"potential_aggregates_{tech}.parquet")
    write_table(
        pd.concat(aggregate_frames, ignore_index=True),
        aggregates_path,
        schema_version=POTENTIAL_TABLE_SCHEMA_VERSION,
        row_model=PotentialAggregateRow,
    )
    return TechPotential(
        technology=tech,
        cf_model=resolved.cf_model_name,
        parameters=dict(resolved.parameters),
        curve_sha256=dict(resolved.curve_sha256),
        scenarios=scenario_results,
        aggregates=aggregates_path,
        weibull_distribution=weibull_path,
    )


def build_potential(
    iso: str,
    technologies: TechnologiesFile,
    country_params: CountryParams,
    run_technologies: Sequence[str],
    experiments_yaml: Path,
    curves_dir: Path,
    *,
    audit_config: AuditConfig,
    production: bool = False,
    geometry: CountryGeometry | None = None,
    candidates_dir: Path | None = None,
    climate_dir: Path | None = None,
    out_dir: Path | None = None,
    siting_dir: Path | None = None,
    wind_cf_integral: str = "exact",
    tables_dir: Path | None = None,
) -> PotentialSummary:
    """F5 for `iso` and the technologies of the run, in the three land scenarios.

    Implements: M-F5-01 to M-F5-06.

    Raises:
        MissingParameterError: any technology lacks a parameter, curve or rule; raised before any input is read.
        InputRangeError: a candidate-cell input is outside its sanity range in `audit_config` (V-04), or a layer has no declared range.
        SanityError: the country geometry the derived ranges need cannot be read.
    """
    failures: list[str] = []
    resolved: dict[str, ResolvedTechnology] = {}
    for tech in run_technologies:
        try:
            resolved[tech] = resolve_technology(
                iso,
                tech,
                technologies.technologies[tech],
                getattr(country_params.technologies, tech),
                curves_dir,
                production,
                wind_cf_integral,
            )
        except MissingParameterError as exc:
            failures.extend(f"{tech}: {item}" for item in exc.missing)
    if failures:
        raise MissingParameterError(iso, ", ".join(run_technologies), failures)

    ensemble = load_ensemble(experiments_yaml)
    land_availability = load_land_availability(experiments_yaml)
    if ensemble.wind_factor_valid_range is None:
        raise CfModelError("experiments.yaml has no wind_factor_valid_range (M-F4-07)")
    candidates_dir = candidates_dir or core_paths.output_dir(iso, "land_eligibility", "data")
    climate_dir = climate_dir or core_paths.output_dir(iso, "climate_forcing", "data")
    siting_dir = siting_dir or core_paths.output_dir(iso, "siting_layers", "data")
    out_dir = out_dir or potential_dir(iso)
    members_file = Path(climate_dir) / scaled_name("climate_forcing", "members.yaml")
    forcing_path = Path(climate_dir) / scaled_name("climate_forcing", "forcing.parquet")
    masked_path = Path(climate_dir) / scaled_name("climate_forcing", "forcing_masked.parquet")
    for needed in (members_file, forcing_path, masked_path):
        if not needed.is_file():
            raise FileNotFoundError(f"F5 input missing (F4 must have run): {needed}")
    member_entries = yaml.safe_load(members_file.read_text(encoding="utf-8"))["members"]
    members = [m["member"] for m in member_entries]
    member_channels = {m["member"]: m.get("channels", {}) for m in member_entries}

    geometry = geometry if geometry is not None else load_country_geometry(iso)
    result: dict[str, TechPotential] = {}
    for tech, res in resolved.items():
        ranges = resolve_input_ranges(
            iso,
            audit_config,
            geometry,
            [*technologies.technologies[tech].resource_layers, *DISTANCE_COLUMNS],
        )
        paths = {
            s: Path(candidates_dir) / scaled_name("land_eligibility", f"candidates_{tech}__{s}.parquet")
            for s in LAND_SCENARIOS
        }
        absent = [p.name for p in paths.values() if not p.is_file()]
        if absent:
            raise FileNotFoundError(f"F5 input missing (F3 must have run): {absent}")
        result[tech] = build_technology_potential(
            iso,
            res,
            candidates_paths=paths,
            forcing_path=forcing_path,
            forcing_masked_path=masked_path,
            members=members,
            wind_valid_range=ensemble.wind_factor_valid_range,
            out_dir=Path(out_dir),
            input_ranges=ranges,
            production=production,
            member_channels=member_channels,
            elevation_sensitivity_m=elevation_sensitivity_m(land_availability, tech),
            eligibility_dir=Path(candidates_dir),
            siting_dir=Path(siting_dir),
            tables_dir=tables_dir,
        )
    return PotentialSummary(country_code=iso, technologies=result)
