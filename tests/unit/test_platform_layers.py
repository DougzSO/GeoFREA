"""V3-06: cell layers, supply bins, the reduced LCOE form against the kernel of F6 (synthetic cells only)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from geofrea.lcoe_modeling.kernel import CellInputs, SampleInputs, lcoe_block
from geofrea_platform import layers as L
from geofrea_platform.bundle import _check_cell_layers
from geofrea_platform.contract import FORBIDDEN_CELL_FIELDS, CellLayers
from geofrea_platform.reduced import degradation_bounds, lcoe_reduced
from geofrea_platform.source import SourceError

ZONES = {f"T{z}": {"median": 0.003 + 0.001 * z, "mean": 0.004 + 0.001 * z} for z in range(1, 8)}
PARAMS = {
    "capex_usd_per_kw": 800.0,
    "opex_fixed_frac": 0.025,
    "opex_var_usd_per_mwh": 1.5,
    "lifetime_years": 30.0,
    "discount_rate": 0.06,
    "degradation_weight": 0.4,
    "line_cost_usd_per_km": 400000.0,
    "bay_cost_usd": 3e6,
    "road_cost_usd_per_km": 0.0,
    "tortuosity_grid": 1.25,
    "tortuosity_road": 1.25,
    "reference_project_mw": 100.0,
    "transmission_loss_per_km": 0.0,
    "energy_parameter": -0.003,
}


def test_reduced_form_equals_the_kernel_of_f6() -> None:
    rng = np.random.default_rng(1)
    n = 300
    cf, dist = rng.uniform(0.05, 0.6, n), rng.uniform(0, 300, n)
    low = rng.uniform(0.001, 0.01, n)
    high = low + rng.uniform(0, 0.01, n)
    p = rng.uniform(10, 500, n)
    cells = CellInputs(
        p_mw=p,
        dist_sub_km=dist,
        dist_road_km=np.zeros(n),
        energy_mwh=p * 8760 * cf,
        energy_offset=np.ones(n),
        energy_slope=np.zeros(n),
        degradation_low=low,
        degradation_high=high,
    )
    kernel = lcoe_block(cells, SampleInputs.from_mapping({k: v for k, v in PARAMS.items()}, 1))[
        :, 0
    ]
    assert np.max(np.abs(lcoe_reduced(cf, dist, low, high, PARAMS) - kernel) / kernel) < 1e-12


def test_lcoe_falls_with_capacity_factor_so_the_median_lcoe_is_the_lcoe_at_the_median() -> None:
    rng = np.random.default_rng(2)
    cf = rng.uniform(0.1, 0.5, (50, 15))
    dist, low, high = 40.0, 0.004, 0.009
    per_member = lcoe_reduced(cf, dist, low, high, PARAMS)
    assert np.allclose(
        np.median(per_member, axis=1),
        lcoe_reduced(np.median(cf, axis=1), dist, low, high, PARAMS),
        rtol=1e-12,
    )


def test_degradation_bounds_cap_the_zone_and_drop_zone_zero() -> None:
    low, high, known = degradation_bounds(np.array([0, 1, 7, 9]), ZONES)
    assert known.tolist() == [False, True, True, True]
    assert low[2] == low[3] and high[2] == high[3]  # zone 9 takes the bounds of zone 7
    assert (high >= low).all()


def _frame(n: int = 400, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    zone = rng.integers(1, 4, n)
    low, high, _ = degradation_bounds(zone, ZONES)
    return pd.DataFrame(
        {
            "cf_m0": rng.uniform(0.15, 0.3, n),
            "cf_median": rng.uniform(0.15, 0.3, n),
            "dist_sub_km": rng.uniform(0, 80, n),
            "degradation_low": low,
            "degradation_high": high,
            "p_mw": rng.uniform(20, 200, n),
        }
    )


def test_bins_keep_capacity_and_energy_and_never_hold_one_cell() -> None:
    frame = _frame()
    rows = L.supply_bin_rows("central", {"m0": (frame["cf_m0"].to_numpy(), frame)})
    table = pd.DataFrame(rows, columns=["s", "m", "cf", "dist", "low", "high", "cap"])
    assert table["cap"].sum() == pytest.approx(frame["p_mw"].sum(), rel=1e-12)
    assert (table["cap"] * table["cf"]).sum() == pytest.approx(
        (frame["p_mw"] * frame["cf_m0"]).sum(), rel=1e-12
    )
    assert len(table) < len(frame)  # bins, not cells


def _check(out: Path, tech: str) -> list[str]:
    doc = CellLayers.model_validate_json(
        (out / f"cell_layers_ZZZ_{tech}.json").read_text(encoding="utf-8")
    )
    return _check_cell_layers(out, doc)


def test_grid_refuses_cells_off_the_regular_grid() -> None:
    frame = pd.DataFrame(
        {
            "row": [10, 10, 11],
            "col": [5, 6, 5],
            "lat_c": [1.0, 1.0, 0.95],
            "lon_c": [2.0, 2.05, 2.0],
        }
    )
    origin_lon, origin_lat, rows, cols, flat = L.grid_of(frame)
    assert (rows, cols) == (2, 2) and flat.tolist() == [0, 1, 2]
    assert origin_lon == pytest.approx(1.975) and origin_lat == pytest.approx(1.025)
    with pytest.raises(SourceError, match="regular"):
        L.grid_of(frame.assign(lon_c=[2.0, 2.07, 2.0]))


class FakeSource:
    """Stands in for RoundSource: potential and candidates of three land scenarios for one tiny country."""

    round_id = "r"

    def __init__(self) -> None:
        rng = np.random.default_rng(4)
        self.n = 60
        self.cells = pd.DataFrame(
            {
                "cell_id": np.arange(self.n),
                "row": 100 + np.arange(self.n) // 10,
                "col": 200 + np.arange(self.n) % 10,
                "dist_sub_km": rng.uniform(0, 50, self.n),
                "pvcz_zone": rng.integers(1, 4, self.n).astype("int8"),
            }
        )
        self.cells["lat_c"] = 5 - self.cells["row"] * 0.05 + 100 * 0.05 - 0.025
        self.cells["lon_c"] = self.cells["col"] * 0.05 - 200 * 0.05 + 10 + 0.025
        members = ["m0"] + [f"m{i}" for i in range(1, 16)]
        self.potential = pd.DataFrame(
            {
                "cell_id": np.repeat(self.cells["cell_id"].to_numpy(), 16),
                "member": np.tile(members, self.n),
                "P_MW": np.repeat(rng.uniform(10, 100, self.n), 16),
                "CF": rng.uniform(0.15, 0.3, self.n * 16),
            }
        )

    def table(self, iso, phase, name, artifact_key=None, columns=None):
        frame = self.potential if phase == "technical_potential" else self.cells
        return (frame[columns] if columns else frame).copy()


def _config(tmp: Path) -> Path:
    path = tmp / "parameters.json"
    path.write_text(
        json.dumps(
            {
                "countries": {
                    "ZZZ": {
                        "technologies": {
                            "solar": {"degradation_by_zone": {"zones": ZONES}},
                            "wind": {"degradation_rate": {"range": {"min": 0.002, "max": 0.005}}},
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_layers_are_written_and_validate(tmp_path: Path, tech: str) -> None:
    config = _config(tmp_path)
    out = tmp_path / "bundle"
    out.mkdir()
    files = L.build_country_technology(FakeSource(), "ZZZ", tech, out, config)  # type: ignore[arg-type]
    names = {p.name for p in files}
    assert f"cell_layers_ZZZ_{tech}.json" in names
    doc = json.loads((out / f"cell_layers_ZZZ_{tech}.json").read_text(encoding="utf-8"))
    assert not any(FORBIDDEN_CELL_FIELDS.match(layer["name"]) for layer in doc["layers"])
    assert {layer["name"] for layer in doc["layers"]} >= {
        "cf_median",
        "dist_sub_km",
        "degradation_low",
        "n_members",
    }
    assert doc["n_cells"] == 60
    assert _check(out, tech) == []
    members = np.fromfile(out / f"cell_n_members_ZZZ_{tech}.f32", dtype="<f4")
    assert (members == 15).all()
    cf = np.fromfile(out / f"cell_cf_median_ZZZ_{tech}.f32", dtype="<f4")
    mn, mx = (np.fromfile(out / f"cell_cf_{k}_ZZZ_{tech}.f32", dtype="<f4") for k in ("min", "max"))
    assert ((mn <= cf) & (cf <= mx)).all()


def test_a_broken_layer_file_is_reported(tmp_path: Path) -> None:
    config = _config(tmp_path)
    out = tmp_path / "bundle"
    out.mkdir()
    L.build_country_technology(FakeSource(), "ZZZ", "wind", out, config)  # type: ignore[arg-type]
    (out / "cell_cf_median_ZZZ_wind.f32").write_bytes(b"\x00\x00\x00\x00")
    assert any("values" in p for p in _check(out, "wind"))
    np.array([np.nan] * 60, dtype="<f4").tofile(out / "cell_cf_median_ZZZ_wind.f32")
    assert any("not finite" in p for p in _check(out, "wind"))


def test_reduced_form_matches_the_reference_vectors_of_the_browser_kernel() -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "web"
        / "tests"
        / "fixtures"
        / "lcoe_reference_vectors.json"
    )
    doc = json.loads(path.read_text(encoding="utf-8"))
    c = {k: np.asarray(v, dtype=float) for k, v in doc["cells"].items()}
    assert len(doc["parameters"]) == len(doc["lcoe"]) >= 10
    for params, expected in zip(doc["parameters"], doc["lcoe"], strict=True):
        got = lcoe_reduced(
            c["cf"], c["dist_sub_km"], c["degradation_low"], c["degradation_high"], params
        )
        assert np.allclose(got, np.asarray(expected, dtype=float), rtol=1e-9)


def test_the_invented_layers_of_the_synthetic_bundle_are_the_ones_the_script_writes(
    tmp_path: Path,
) -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "write_synthetic_layers", root / "scripts" / "platform" / "write_synthetic_layers.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main(tmp_path)
    for written in sorted(tmp_path.glob("cell_*")) + sorted(tmp_path.glob("supply_bins_*")):
        assert (
            written.read_bytes() == (root / "web" / "synthetic_bundle" / written.name).read_bytes()
        ), written.name
