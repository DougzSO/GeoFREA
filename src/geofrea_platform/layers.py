"""Cell layers and supply bins of the Cost and Potential maps (V3-06, decision D2 option B).

Per country and technology, for the candidate cells of the central land scenario: the capacity factor of `m0` and the median, minimum and maximum
over the 15 ensemble members, the number of members found, the distance to the substation and the degradation bounds (derived from the thermal
zone, never the zone itself). Per land scenario (restrictive, central, permissive) the capacity appears only in bins of capacity factor,
distance and degradation bounds. Nothing here holds eligible area, exclusion areas, elevation or capacity per cell.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from geofrea_platform.contract import SUPPLY_BIN_COLUMNS, CellLayer, CellLayers, SupplyBins
from geofrea_platform.reduced import degradation_bounds
from geofrea_platform.source import RoundSource, SourceError

STEP = 0.05
REFERENCE_MEMBER = "m0"
LAND_SCENARIOS = ("restrictive", "central", "permissive")
NULL = -9999.0
CF_STEP = 0.01
DIST_STEP_KM = 5.0
LAYERS = (
    ("cf_m0", "1"),
    ("cf_median", "1"),
    ("cf_min", "1"),
    ("cf_max", "1"),
    ("n_members", "members"),
    ("dist_sub_km", "km"),
    ("degradation_low", "1/year"),
    ("degradation_high", "1/year"),
)


def degradation_model(config_file: Path, iso: str, technology: str):
    """`(zones or None, (low, high) or None)`: the zone table of PV, or the one pair of wind, from `config/parameters.json`."""
    tech = json.loads(config_file.read_text(encoding="utf-8"))["countries"][iso]["technologies"][
        technology
    ]
    if "degradation_by_zone" in tech:
        return tech["degradation_by_zone"]["zones"], None
    rng = tech["degradation_rate"]["range"]
    return None, (float(rng["min"]), float(rng["max"]))


def scenario_cells(
    source: RoundSource, iso: str, technology: str, scenario: str, config_file: Path
) -> pd.DataFrame:
    """One row per usable candidate cell: position, distance, degradation bounds, `m0` capacity factor and capacity, ensemble statistics."""
    potential = source.table(
        iso,
        "technical_potential",
        f"potential_{technology}__{scenario}__0p05.parquet",
        columns=["cell_id", "member", "P_MW", "CF"],
    )
    wanted = ["cell_id", "row", "col", "lat_c", "lon_c", "dist_sub_km"]
    solar = technology == "solar"
    candidates = source.table(
        iso,
        "land_eligibility",
        f"candidates_{technology}__{scenario}__0p05.parquet",
        columns=wanted + (["pvcz_zone"] if solar else []),
    )
    if candidates["cell_id"].duplicated().any():
        raise SourceError(f"{iso} {technology} {scenario}: duplicated cell_id in the candidates")
    zones, single = degradation_model(config_file, iso, technology)
    if zones is not None:
        low, high, known = degradation_bounds(candidates["pvcz_zone"].to_numpy(), zones)
    else:
        low = np.full(len(candidates), single[0])
        high = np.full(len(candidates), single[1])
        known = np.ones(len(candidates), dtype=bool)
    candidates = candidates.assign(degradation_low=low, degradation_high=high)
    candidates = candidates[known & np.isfinite(candidates["dist_sub_km"].to_numpy())]
    potential["member"] = potential["member"].astype(str)
    ref = potential[potential["member"] == REFERENCE_MEMBER].set_index("cell_id")
    others = potential[potential["member"] != REFERENCE_MEMBER]
    wide = others.pivot(index="cell_id", columns="member", values="CF")
    stats = pd.DataFrame(
        {
            "cf_median": np.nanmedian(wide.to_numpy(), axis=1),
            "cf_min": np.nanmin(wide.to_numpy(), axis=1),
            "cf_max": np.nanmax(wide.to_numpy(), axis=1),
            "n_members": wide.notna().sum(axis=1).to_numpy(),
        },
        index=wide.index,
    )
    frame = candidates.set_index("cell_id").join(stats, how="inner")
    frame["cf_m0"] = ref["CF"].reindex(frame.index)
    frame["p_mw"] = ref["P_MW"].reindex(frame.index)
    return frame.reset_index().sort_values(["row", "col"], kind="stable").reset_index(drop=True)


def grid_of(frame: pd.DataFrame) -> tuple[float, float, int, int, np.ndarray]:
    """`(origin_lon, origin_lat, rows, cols, flat index)` of the cells; refuses a position that does not follow the 0.05 degree grid."""
    rmin, cmin = int(frame["row"].min()), int(frame["col"].min())
    rows = int(frame["row"].max()) - rmin + 1
    cols = int(frame["col"].max()) - cmin + 1
    origin_lon = frame["lon_c"] - STEP / 2 - (frame["col"] - cmin) * STEP
    origin_lat = frame["lat_c"] + STEP / 2 + (frame["row"] - rmin) * STEP
    if np.ptp(origin_lon) > 1e-6 or np.ptp(origin_lat) > 1e-6:
        raise SourceError("the candidate cells do not lie on one regular 0.05 degree grid")
    flat = (frame["row"] - rmin).to_numpy(dtype="int64") * cols + (frame["col"] - cmin).to_numpy(
        dtype="int64"
    )
    return float(origin_lon.iloc[0]), float(origin_lat.iloc[0]), rows, cols, flat


MAX_SHARE = 0.001  # a bin holds at most this share of the national energy, when it can be split (action 5: 1% at every step)
MIN_CELLS = 2  # a bin is never split into bins with fewer cells: capacity is never the capacity of one cell (D2)
MAX_LEVEL = 10  # each level halves the steps of capacity factor and distance


def _merge_small(data: pd.DataFrame, parts: list[np.ndarray]) -> list[np.ndarray]:
    """Parts with fewer than `MIN_CELLS` cells join the largest part that has the same degradation pair (or each other); a part that cannot
    reach `MIN_CELLS` this way keeps its place only when it is the whole set, so a bin never holds fewer cells than `MIN_CELLS`."""
    pair = [(float(data["low"].iloc[p[0]]), float(data["high"].iloc[p[0]])) for p in parts]
    big = [i for i, p in enumerate(parts) if len(p) >= MIN_CELLS]
    result = {i: parts[i] for i in big}
    small_by_pair: dict[tuple[float, float], list[np.ndarray]] = {}
    for i, p in enumerate(parts):
        if i not in result:
            small_by_pair.setdefault(pair[i], []).append(p)
    for key, group in small_by_pair.items():
        merged = np.concatenate(group)
        host = [i for i in big if pair[i] == key]
        if host:
            best = max(host, key=lambda i: len(result[i]))
            result[best] = np.concatenate([result[best], merged])
        elif len(merged) >= MIN_CELLS:
            result[len(parts) + len(result)] = merged
        else:
            return [np.concatenate(parts)]  # cannot keep the split without a bin under the minimum
    return list(result.values())


def _groups(
    data: pd.DataFrame,
    index: np.ndarray,
    cf_step: float,
    dist_step: float,
    total_e: float,
    level: int,
) -> list[np.ndarray]:
    """Index arrays of the bins of the cells `index`: coarse bins, split again while a bin is heavy and the split keeps `MIN_CELLS` cells."""
    sub = data.iloc[index]
    keys = pd.DataFrame(
        {
            "a": np.floor(sub["cf"].to_numpy() / cf_step).astype(np.int64),
            "b": np.floor(sub["dist"].to_numpy() / dist_step).astype(np.int64),
            "c": sub["low"].to_numpy(),
            "d": sub["high"].to_numpy(),
        }
    )
    out: list[np.ndarray] = []
    for positions in keys.groupby(["a", "b", "c", "d"], sort=True).indices.values():
        members = index[positions]
        heavy = float(sub["e"].to_numpy()[positions].sum()) / total_e > MAX_SHARE
        if heavy and level < MAX_LEVEL and len(members) >= 2 * MIN_CELLS:
            parts = _merge_small(
                data, _groups(data, members, cf_step / 2, dist_step / 2, total_e, level + 1)
            )
            if len(parts) > 1:
                out += parts
                continue
        out.append(members)
    return out


def supply_bin_rows(
    scenario: str, frames: dict[str, tuple[np.ndarray, pd.DataFrame]]
) -> list[list[str | float]]:
    """Rows `(land scenario, member, cf, dist, low, high, capacity)` for the members `m0` and `median` of one land scenario.

    A bin is a set of cells with the same degradation pair and close capacity factor and distance (`CF_STEP`, `DIST_STEP_KM`, halved while
    a bin holds more than `MAX_SHARE` of the energy and keeps `MIN_CELLS` cells). The capacity factor and the distance of a bin are
    capacity-weighted means, so the energy of the bin is the energy of its cells.
    """
    out: list[list[str | float]] = []
    for member, (cf, frame) in frames.items():
        p_all = frame["p_mw"].to_numpy(dtype="float64")
        ok = np.isfinite(cf) & (cf > 0) & np.isfinite(p_all) & (p_all > 0)
        data = pd.DataFrame(
            {
                "cf": cf[ok],
                "dist": frame["dist_sub_km"].to_numpy()[ok],
                "low": frame["degradation_low"].to_numpy()[ok],
                "high": frame["degradation_high"].to_numpy()[ok],
                "p": p_all[ok],
            }
        )
        data["e"] = data["p"] * data["cf"]
        total_e = float(data["e"].sum())
        for members in _groups(data, np.arange(len(data)), CF_STEP, DIST_STEP_KM, total_e, 0):
            g = data.iloc[members]
            p = float(g["p"].sum())
            out.append(
                [
                    scenario,
                    member,
                    float((g["cf"] * g["p"]).sum() / p),
                    float((g["dist"] * g["p"]).sum() / p),
                    float(g["low"].iloc[0]),
                    float(g["high"].iloc[0]),
                    p,
                ]
            )
    return out


def build_country_technology(
    source: RoundSource, iso: str, technology: str, out: Path, config_file: Path
) -> list[Path]:
    """Write the layers, the index and the supply bins of one country and technology; returns the files written."""
    written: list[Path] = []
    bins: list[list[str | float]] = []
    central: pd.DataFrame | None = None
    for scenario in LAND_SCENARIOS:
        frame = scenario_cells(source, iso, technology, scenario, config_file)
        if frame.empty:
            raise SourceError(f"{iso} {technology} {scenario}: no usable cell")
        bins += supply_bin_rows(
            scenario,
            {
                "m0": (frame["cf_m0"].to_numpy(dtype="float64"), frame),
                "median": (frame["cf_median"].to_numpy(dtype="float64"), frame),
            },
        )
        if scenario == "central":
            central = frame
    assert central is not None
    origin_lon, origin_lat, rows, cols, flat = grid_of(central)
    stem = f"{iso}_{technology}"
    index_file = f"cell_index_{stem}.i32"
    flat.astype("<i4").tofile(out / index_file)
    written.append(out / index_file)
    layers: list[CellLayer] = []
    for name, unit in LAYERS:
        values = central[name].to_numpy(dtype="float64")
        values = np.where(np.isfinite(values), values, NULL).astype("<f4")
        file = f"cell_{name}_{stem}.f32"
        values.tofile(out / file)
        written.append(out / file)
        layers.append(CellLayer(name=name, file=file, dtype="float32", unit=unit, null_value=NULL))
    bins_file = f"supply_bins_{stem}.json"
    model = SupplyBins(
        country=iso,
        technology=technology,  # type: ignore[arg-type]
        cf_step=CF_STEP,
        dist_step_km=DIST_STEP_KM,
        columns=list(SUPPLY_BIN_COLUMNS),
        rows=bins,
    )
    (out / bins_file).write_text(
        json.dumps(
            json.loads(model.model_dump_json()),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written.append(out / bins_file)
    layers_file = f"cell_layers_{stem}.json"
    cl = CellLayers(
        country=iso,
        technology=technology,  # type: ignore[arg-type]
        step_deg=STEP,  # type: ignore[arg-type]
        origin_lon=origin_lon,
        origin_lat=origin_lat,
        rows=rows,
        cols=cols,
        n_cells=len(central),
        index_file=index_file,
        layers=layers,
        supply_bins_file=bins_file,
    )
    (out / layers_file).write_text(
        json.dumps(
            json.loads(cl.model_dump_json()),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written.append(out / layers_file)
    return written
