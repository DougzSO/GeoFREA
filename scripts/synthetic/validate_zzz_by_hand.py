# ruff: noqa
"""Hand validation of the synthetic country ZZZ, phase by phase (audit 2026-10, item 7).

Every expected value is computed here from the inputs of the phase with plain numpy/scipy, from the formula of METHODOLOGY and WITHOUT importing
anything from `geofrea` (the point is an independent implementation). The obtained value is read from the artifact the phase wrote. The script
prints a Markdown table (what, expected, obtained, difference, tolerance, result) and exits 1 if any row fails.

Usage: python validate_zzz_by_hand.py <data dir of a finished ZZZ run, e.g. pytest --basetemp=... zzz_data0> [technology]

The parameters are read from `config/parameters.json`.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import xarray as xr
import yaml
from pyproj import Geod
from scipy import integrate
from scipy.interpolate import RegularGridInterpolator

DATA = Path(sys.argv[1])
TECH = sys.argv[2] if len(sys.argv) > 2 else "wind"
REPO = Path(__file__).resolve().parents[2]
OUT = DATA / "outputs" / "ZZZ"
SFX = "__0p05"  # the suffix of the default scale in the names of the files of F3 onward; written here, the validator imports no pipeline code
COUNTRY = json.loads(
    (
        DATA / "parameters_synthetic.json"
        if (DATA / "parameters_synthetic.json").is_file()
        else REPO / "config" / "parameters.json"
    ).read_text(encoding="utf-8")
)["countries"]["ZZZ"]
PARAMS = COUNTRY["technologies"]
CONN = COUNTRY["connection"]  # Group 3: USD 2024 in the synthetic world, so the cost values need no conversion
EXPERIMENTS = yaml.safe_load((DATA / "experiments_zzz.yaml").read_text(encoding="utf-8"))
CELL_DEG, PIXEL_DEG = 0.05, 0.01
HOURS = 8760.0
RHO0 = 1.225
ROWS: list[tuple[str, str, float, float, float, bool]] = []
EXPECT: dict[
    str, float
] = {}  # values recomputed by hand that a test may pin (printed as JSON after the table)


def val(tech: str, key: str) -> float:
    return float(PARAMS[tech][key]["value"])


def conn(key: str) -> float:
    return float(CONN[key]["value"])


def degradation_bounds(zone: int) -> tuple[float, float]:
    """The bounds of the annual degradation of a cell, from the parameters file alone: wind has one range; PV the median and the larger of median and mean
    of its thermal zone (T1 to T7; a hotter zone takes T7)."""
    if TECH == "wind":
        r = PARAMS["wind"]["degradation_rate"]["range"]
        return float(r["min"]), float(r["max"])
    z = PARAMS["solar"]["degradation_by_zone"]["zones"][f"T{min(int(zone), 7)}"]
    return float(z["median"]), max(float(z["median"]), float(z["mean"]))


def check(label: str, expected: float, obtained: float, tol: float, relative: bool = True) -> None:
    diff = abs(expected - obtained)
    scale = max(abs(expected), 1e-300) if relative else 1.0
    ok = bool(diff / scale <= tol) if np.isfinite(diff) else False
    ROWS.append((label, f"{expected:.10g}", obtained, diff, tol, ok))


def check_text(label: str, expected: str, obtained: str) -> None:
    ROWS.append(
        (label, expected, obtained, 0.0 if expected == obtained else 1.0, 0.0, expected == obtained)
    )


def table(rel: str) -> pd.DataFrame:
    return pd.read_parquet(OUT / rel)


# ---------------------------------------------------------------------------------------------------------------------------------------
# F3 land eligibility: eligible area of a cell = sum over its pixels of (eligible fraction x geodesic pixel area)
# ---------------------------------------------------------------------------------------------------------------------------------------
A_WGS84, F_WGS84 = 6378137.0, 1 / 298.257223563
E2 = F_WGS84 * (2 - F_WGS84)


def pixel_area_km2(lat_south: float, lat_north: float, dlon_deg: float) -> float:
    """Area of a lat-lon rectangle on the WGS84 ellipsoid by integrating the area element (independent of any closed form)."""

    def element(phi: float) -> float:
        s = math.sin(phi)
        return A_WGS84**2 * (1 - E2) * math.cos(phi) / (1 - E2 * s * s) ** 2

    inner, _ = integrate.quad(
        element, math.radians(lat_south), math.radians(lat_north), epsabs=1e-3, epsrel=1e-12
    )
    return inner * math.radians(dlon_deg) / 1e6


CELL_PIXELS: list[tuple[float, float, float]] = []  # (lon, lat, eligible area in km2) of the pixels of the cell checked, for the wind CF per pixel


def validate_f3() -> pd.Series:
    cand = table(f"land_eligibility/data/candidates_{TECH}__central{SFX}.parquet")
    cell = cand.loc[cand["eligible_area_km2"].idxmax()]
    with rasterio.open(OUT / f"land_eligibility/data/eligible_fraction_{TECH}{SFX}.tif") as src:
        data = src.read(1).astype("float64")
        nodata = src.nodata
        t = src.transform
        total_elig = total_area = 0.0
        for r in range(data.shape[0]):
            for c in range(data.shape[1]):
                lon, lat = t * (c + 0.5, r + 0.5)
                if (
                    abs(lat - cell["lat_c"]) < CELL_DEG / 2
                    and abs(lon - cell["lon_c"]) < CELL_DEG / 2
                ):
                    a = pixel_area_km2(lat - PIXEL_DEG / 2, lat + PIXEL_DEG / 2, PIXEL_DEG)
                    total_area += a
                    f = data[r, c]
                    w = 0.0 if (nodata is not None and f == nodata) or not np.isfinite(f) else f * a
                    total_elig += w
                    if w > 0:
                        CELL_PIXELS.append((lon, lat, w))
    check(
        f"F3 cell {int(cell['cell_id'])}: cell_area_km2 (sum of 25 geodesic pixel areas)",
        total_area,
        float(cell["cell_area_km2"]),
        1e-4,
    )
    check(
        f"F3 cell {int(cell['cell_id'])}: eligible_area_km2 (sum fraction x pixel area)",
        total_elig,
        float(cell["eligible_area_km2"]),
        1e-4,
    )
    check_group3_layers(cell)
    return cell


def haversine_km(lon1, lat1, lon2, lat2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def check_group3_layers(cell: pd.Series) -> None:
    """D_sub (the eligible-area mean of the distance of each pixel centre to the nearest substation at or above the threshold) and the thermal zone of the cell."""
    grid = json.loads(
        (DATA / "fixtures" / "synthetic_zzz" / "raw" / "infrastructure_grid" / "ZZZ" / "ZZZ_grid_osm.geojson").read_text(encoding="utf-8")
    )["features"]
    threshold = conn("poi_voltage_threshold_kv")
    subs = [
        f["geometry"]["coordinates"]
        for f in grid
        if f["properties"].get("power") == "substation"
        and f["geometry"]["type"] == "Point"
        and float(f["properties"]["voltage"]) / 1000.0 >= threshold
    ]
    # The POI layer measures the geodesic distance from the centre of each pixel to the exact point of the substation (COMMAND 115, M-F2a-03): the point is not
    # moved to a pixel centre. The pixel centres of the cell come from CELL_PIXELS; the substations are the points of the fixture at or above the threshold
    # (all of them lie in the country of the fixture, so the rule "the pixel that holds the point is in the country mask" keeps every one).
    geod = Geod(ellps="WGS84")
    total_w = sum(w for _, _, w in CELL_PIXELS)
    EXPECT["substation_points"] = [list(c) for c in sorted(subs)]
    label = f"F3 cell {int(cell['cell_id'])}: dist_sub_km"
    # The eligible-area mean of the minimum, over the substations, of the WGS84 geodesic (pyproj.Geod, independent of the nearest-neighbour tree of the layer)
    # from each pixel centre to the exact substation point.
    mean = sum(w * min(geod.inv(lon, lat, sx, sy)[2] / 1000.0 for sx, sy in subs) for lon, lat, w in CELL_PIXELS) / total_w
    check(
        f"{label} (eligible-area mean of the WGS84 geodesic (pyproj.Geod) from each pixel centre to the nearest exact substation point of {sorted(subs)})",
        mean,
        float(cell["dist_sub_km"]),
        1e-6,
    )
    points = pd.read_csv(DATA / "external" / "pvcz" / "pvcz_2019_ver0p2_t_equiv_rack_1p1eV_zone.csv")
    nearest = min(
        points.itertuples(), key=lambda r: haversine_km(cell["lon_c"], cell["lat_c"], r.lon, r.lat)
    )
    check(
        f"F3 cell {int(cell['cell_id'])}: pvcz_zone (nearest PVCZ land point, package number + 1)",
        float(nearest.T_equiv_rack_1p1eV_zone + 1),
        float(cell["pvcz_zone"]),
        0.0,
        relative=False,
    )


# ---------------------------------------------------------------------------------------------------------------------------------------
# F4 climate forcing: change factors of one member at one cell centre from the miniature CMIP6 files
# ---------------------------------------------------------------------------------------------------------------------------------------
MEMBER = "m_gfdl_esm4_ssp370_2041_2070"


def native(model: str, exp: str, var: str, y0: int, y1: int) -> xr.DataArray:
    path = DATA / "raw" / "cmip6" / "_global" / model / f"{model}_{exp}_{var}.nc"
    ds = xr.open_dataset(path)
    da = (
        ds[var].sel(time=slice(f"{y0}-01-01", f"{y1}-12-31")).astype("float64")
    )  # the files are float32: sum in double
    return da.mean("time").load()


def nbhd3(a: np.ndarray) -> np.ndarray:
    out = np.full_like(a, np.nan)
    for i in range(1, a.shape[0] - 1):
        for j in range(1, a.shape[1] - 1):
            out[i, j] = a[i - 1 : i + 2, j - 1 : j + 2].mean()
    return out


def bilinear(
    lat: np.ndarray, lon: np.ndarray, field: np.ndarray, plat: float, plon: float
) -> float:
    return float(RegularGridInterpolator((lat, lon), field, method="linear")((plat, plon)))


def validate_f4(cell: pd.Series) -> None:
    ref = {v: native("gfdl_esm4", "historical", v, 1995, 2014) for v in ("rsds", "tas", "sfcWind")}
    win = {v: native("gfdl_esm4", "ssp370", v, 2041, 2070) for v in ("rsds", "tas", "sfcWind")}
    lat, lon = ref["rsds"].lat.values, ref["rsds"].lon.values
    # the native grid ascends in lat and lon here; the cell must lie inside the interior ring so the 3x3 neighbourhood exists
    d_rsds = (win["rsds"] / ref["rsds"]).values
    d_t = (win["tas"] - ref["tas"]).values
    d_w = nbhd3(win["sfcWind"].values) / nbhd3(ref["sfcWind"].values)
    plat, plon = float(cell["lat_c"]), float(cell["lon_c"])
    forcing = table(f"climate_forcing/data/forcing{SFX}.parquet")
    row = forcing[
        (forcing["cell_id"] == int(cell["cell_id"])) & (forcing["member"] == MEMBER)
    ].iloc[0]
    check(
        f"F4 {MEMBER} cell {int(cell['cell_id'])}: delta_rsds (ratio of window and reference means, bilinear)",
        bilinear(lat, lon, d_rsds, plat, plon),
        float(row["delta_rsds"]),
        5e-7,  # the phase averages float32 fields in float32: single-precision rounding of the inputs
    )
    check(
        "F4 same: dT (difference of means, K; single-precision tolerance 2e-4 K)",
        bilinear(lat, lon, d_t, plat, plon),
        float(row["dT"]),
        2e-4,
        relative=False,
    )
    inner = (slice(1, -1), slice(1, -1))
    wv = bilinear(lat[1:-1], lon[1:-1], d_w[inner], plat, plon)
    check(
        "F4 same: delta_wind (3x3 neighbourhood ratio, bilinear)",
        wv,
        float(row["delta_wind"]),
        1e-7,  # float32 inputs
    )


# ---------------------------------------------------------------------------------------------------------------------------------------
# F5 technical potential
# ---------------------------------------------------------------------------------------------------------------------------------------
def piecewise_power(v: float, vs: np.ndarray, ps: np.ndarray, cut_out: float) -> float:
    if v < vs[0] or v > cut_out:
        return 0.0
    return float(np.interp(v, vs, ps))


def weibull_integral(a_eq: float, k: float, curve: dict) -> float:
    vs, ps = (
        np.array(curve["v_ms"], float),
        np.array(curve["p_kw"], float) / curve["rated_power_kw"],
    )
    pdf = lambda v: (k / a_eq) * (v / a_eq) ** (k - 1) * math.exp(-((v / a_eq) ** k))
    pts = list(vs)
    total = 0.0
    for lo, hi in zip(pts[:-1], pts[1:], strict=True):
        if lo >= curve["cut_out_ms"]:
            break
        val_, _ = integrate.quad(
            lambda v: piecewise_power(v, vs, ps, curve["cut_out_ms"]) * pdf(v),
            lo,
            hi,
            epsabs=0,
            epsrel=1e-12,
        )
        total += val_
    return total


def wind_cf(cell: pd.Series, delta_wind: float, curve: dict, d_t: float = 0.0) -> float:
    h = val("wind", "hub_height_m")
    z1, z2 = (100.0, 150.0) if h <= 150 else (150.0, 200.0)
    a1, a2 = float(cell[f"weibull_a_{int(z1)}m"]), float(cell[f"weibull_a_{int(z2)}m"])
    k1, k2 = float(cell[f"weibull_k_{int(z1)}m"]), float(cell[f"weibull_k_{int(z2)}m"])
    r1, r2 = float(cell[f"air_density_{int(z1)}m"]), float(cell[f"air_density_{int(z2)}m"])
    alpha = math.log(a2 / a1) / math.log(z2 / z1)
    a_h = a1 * (h / z1) ** alpha
    w = (h - z1) / (z2 - z1)
    k_h, rho_h = k1 + w * (k2 - k1), r1 + w * (r2 - r1)
    rho_c = rho_h * 288.15 / (288.15 + d_t)  # METHODOLOGY 14.2.0: the density of the member follows its warming
    a_eq = a_h * (rho_c / RHO0) ** (1 / 3)
    return val("wind", "eta_loss") * weibull_integral(delta_wind * a_eq, k_h, curve)


def wind_cf_pixels(delta_wind: float, curve: dict, d_t: float) -> float:
    """METHODOLOGY 15.3.0 (M-F5-03): the CF of the cell is the mean of the pixel CFs weighted by the eligible area of each pixel (pixels without a value of a layer are left out)."""
    h = val("wind", "hub_height_m")
    heights = (100, 150) if h <= 150 else (150, 200)
    names = [f"{p}_{z}m" for p in ("weibull_a", "weibull_k", "air_density") for z in heights]
    sources = {n: rasterio.open(OUT / f"siting_layers/data/{n}.tif") for n in names}
    try:
        total = weighted = 0.0
        for lon, lat, w in CELL_PIXELS:
            values = {}
            for n, src in sources.items():
                v = float(next(src.sample([(lon, lat)]))[0])
                values[n] = np.nan if (src.nodata is not None and v == src.nodata) else v
            if not all(np.isfinite(v) for v in values.values()):
                continue
            weighted += w * wind_cf(pd.Series(values), delta_wind, curve, d_t)
            total += w
        return weighted / total
    finally:
        for src in sources.values():
            src.close()


def validate_f5(cell: pd.Series) -> dict:
    forcing = table(f"climate_forcing/data/forcing{SFX}.parquet")
    pot = table(f"technical_potential/data/potential_{TECH}__central{SFX}.parquet")
    cid = int(cell["cell_id"])
    p_mw = (
        float(cell["eligible_area_km2"]) * val(TECH, "luf") * val(TECH, "power_density_mw_per_km2")
    )
    out = {}
    if TECH == "wind":
        curve = yaml.safe_load(
            (REPO / "tests" / "fixtures" / "power_curves" / "synthetic_curve.yaml").read_text(
                encoding="utf-8"
            )
        )
        for m in ("m0", MEMBER):
            dw = float(
                forcing[(forcing["cell_id"] == cid) & (forcing["member"] == m)]["delta_wind"].iloc[
                    0
                ]
            )
            d_t = float(
                forcing[(forcing["cell_id"] == cid) & (forcing["member"] == m)]["dT"].iloc[0]
            )
            cf = wind_cf_pixels(dw, curve, d_t)
            row = pot[(pot["cell_id"] == cid) & (pot["member"] == m)].iloc[0]
            check(
                f"F5 wind cell {cid} {m}: CF (Weibull x power curve, numerical quadrature, eligible-area mean of the 25 pixels)",
                cf,
                float(row["CF"]),
                1e-6,
            )
            check(
                f"F5 wind cell {cid} {m}: P_MW = eligible_area x LUF x PD",
                p_mw,
                float(row["P_MW"]),
                1e-9,
            )
            check(
                f"F5 wind cell {cid} {m}: E_MWh = P x CF x 8760",
                p_mw * float(row["CF"]) * HOURS,
                float(row["E_MWh"]),
                1e-9,
            )
            out[m] = (float(row["CF"]), float(row["E_MWh"]), p_mw)
    else:
        for m in ("m0", MEMBER):
            f = forcing[(forcing["cell_id"] == cid) & (forcing["member"] == m)].iloc[0]
            cf = (
                float(cell["pvout_kwh_kwp_day"])
                / 24.0
                * float(f["delta_rsds"])
                * (1 + val("solar", "gamma") * float(f["dT"]))
            )
            row = pot[(pot["cell_id"] == cid) & (pot["member"] == m)].iloc[0]
            check(
                f"F5 solar cell {cid} {m}: CF = PVOUT/24 x delta_rsds x (1 + gamma dT)",
                cf,
                float(row["CF"]),
                1e-9,
            )
            check(
                f"F5 solar cell {cid} {m}: E_MWh = P x CF x 8760",
                p_mw * cf * HOURS,
                float(row["E_MWh"]),
                1e-9,
            )
            out[m] = (float(row["CF"]), float(row["E_MWh"]), p_mw)
    return out


# ---------------------------------------------------------------------------------------------------------------------------------------
# F6 LCOE: textbook form with an explicit loop over the years
# ---------------------------------------------------------------------------------------------------------------------------------------
def lcoe_textbook(
    p_mw: float,
    e_mwh: float,
    dist_sub: float,
    dist_road: float,
    s: dict,
    opex_var: float,
    bounds: tuple[float, float],
) -> float:
    """Group 3 LCOE with plain floats and an explicit loop over the years: the line and road lengths are tortuosity x distance, the connection cost per MW is
    (line + bay + road) over the reference project, the degradation is a position between the bounds of the cell, and the transmission efficiency is 1 - alpha x line length."""
    d = bounds[0] + s["degradation_weight"] * (bounds[1] - bounds[0])
    line_km = s["tortuosity_grid"] * dist_sub
    road_km = s["tortuosity_road"] * dist_road
    per_mw = (
        s["line_cost_usd_per_km"] * line_km + s["bay_cost_usd"] + s["road_cost_usd_per_km"] * road_km
    ) / conn("reference_project_mw")
    capex_total = p_mw * (1000 * s["capex_usd_per_kw"] + per_mw)
    e_first = e_mwh * max(0.0, 1.0 - conn("transmission_loss_per_km") * line_km)
    n = int(round(s["lifetime_years"]))
    num = capex_total
    den = 0.0
    for t in range(1, n + 1):
        e_t = e_first * (1 - d) ** (t - 1)
        opex_t = s["opex_fixed_frac"] * p_mw * 1000 * s["capex_usd_per_kw"] + opex_var * e_t
        num += opex_t / (1 + s["discount_rate"]) ** t
        den += e_t / (1 + s["discount_rate"]) ** t
    return num / den


def validate_f6(cell: pd.Series, f5: dict) -> None:
    import json

    import pyarrow.parquet as pq

    cid = int(cell["cell_id"])
    scen = table(f"lcoe_modeling/data/lcoe_scenarios_{TECH}{SFX}.parquet").set_index("scenario_id")
    summ = table(f"lcoe_modeling/data/lcoe_summary_{TECH}{SFX}.parquet")
    opex_var = val(TECH, "opex_var_usd_per_mwh")
    bounds = degradation_bounds(int(cell["pvcz_zone"]))
    dist_sub, dist_road = float(cell["dist_sub_km"]), float(cell["dist_road_km"])

    def lcoe_of(sid: str, p: float, e: float) -> float:
        return lcoe_textbook(p, e, dist_sub, dist_road, scen.loc[sid].to_dict(), opex_var, bounds)

    for m in ("m0", MEMBER):
        cf, e, p = f5[m]
        row = summ[(summ["cell_id"] == cid) & (summ["member"] == m)].iloc[0]
        check(f"F6 {TECH} cell {cid} {m}: nominal LCOE (textbook loop over the years)", lcoe_of("S00", p, e), float(row["lcoe_nominal"]), 1e-9)
    cf0, e0, p = f5[MEMBER]
    row = summ[(summ["cell_id"] == cid) & (summ["member"] == MEMBER)].iloc[0]
    check("F6 same: envelope low (S15, every parameter at its favorable limit)", lcoe_of("S15", p, e0), float(row["lcoe_envelope_low"]), 1e-9)
    check("F6 same: envelope high (S16, every parameter at its adverse limit)", lcoe_of("S16", p, e0), float(row["lcoe_envelope_high"]), 1e-9)
    one = scen[scen["kind"] == "one_at_a_time"]
    swing_total = 0.0
    for column in [c for c in summ.columns if c.startswith("swing_")]:
        swing_total += float(row[column])
    for column, key in (("swing_capex", "capex_usd_per_kw"), ("swing_wacc", "discount_rate"), ("swing_bay_cost", "bay_cost_usd")):
        rows = one[one["parameter"] == key]
        want = lcoe_of(rows[rows["side"] == "adverse"].index[0], p, e0) - lcoe_of(rows[rows["side"] == "favorable"].index[0], p, e0)
        check(f"F6 same: {column} (adverse minus favorable limit)", want, float(row[column]), 1e-8)
    for column, key in (("swing_lifetime", "lifetime_years"), ("swing_degradation", "degradation_weight")):
        sid = one[one["parameter"] == key].index[0]
        check(f"F6 same: {column} (adverse minus nominal)", lcoe_of(sid, p, e0) - lcoe_of("S00", p, e0), float(row[column]), 1e-8)
    check(
        "F6 same: interaction residual (envelope width minus the sum of the eight swings)",
        (lcoe_of("S16", p, e0) - lcoe_of("S15", p, e0)) - swing_total,
        float(row["interaction_residual"]),
        1e-7,
    )
    # the capacity-factor sensitivity: the energy scales with gamma (solar) or eta_loss (wind) exactly as F5 stores it for the nominal value
    cf_path = OUT / f"lcoe_modeling/data/lcoe_cf_sensitivity_{TECH}{SFX}.parquet"
    meta = json.loads((pq.read_schema(cf_path).metadata or {})[b"geofrea_cf_sensitivity"].decode())
    cf_row = table(f"lcoe_modeling/data/lcoe_cf_sensitivity_{TECH}{SFX}.parquet")
    cf_row = cf_row[(cf_row["cell_id"] == cid) & (cf_row["member"] == MEMBER)].iloc[0]
    forcing = table(f"climate_forcing/data/forcing{SFX}.parquet")
    f = forcing[(forcing["cell_id"] == cid) & (forcing["member"] == MEMBER)].iloc[0]
    for label, x in (("x_min", meta["x_min"]), ("x_max", meta["x_max"])):
        if TECH == "wind":
            e_s = e0 * x / val("wind", "eta_loss")
        else:
            e_s = e0 * (1 + x * float(f["dT"])) / (1 + val("solar", "gamma") * float(f["dT"]))
        check(f"F6 same: LCOE at {label} of {meta['energy_parameter']}", lcoe_of("S00", p, e_s), float(cf_row[f"lcoe_at_{label}"]), 1e-9)


def main() -> int:
    cell = validate_f3()
    validate_f4(cell)
    f5 = validate_f5(cell)
    validate_f6(cell, f5)
    print(f"# Hand validation of ZZZ ({TECH}), data dir {DATA}\n")
    print("| Check | Expected (by hand) | Obtained (artifact) | Difference | Tolerance | Result |")
    print("|---|---|---|---|---|---|")
    for label, exp, got, diff, tol, ok in ROWS:
        got_s = got if isinstance(got, str) else f"{got:.10g}"
        print(f"| {label} | {exp} | {got_s} | {diff:.3g} | {tol:g} | {'PASS' if ok else 'FAIL'} |")
    failed = [r for r in ROWS if not r[5]]
    print(f"\n{len(ROWS) - len(failed)} of {len(ROWS)} checks pass.")
    print("EXPECTED " + json.dumps(EXPECT, sort_keys=True))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
