"""OQ-128 development framework: spatial nulls for the regional coherence R of H1, validated on synthetic fields over the REAL fleet geometry.

Only the fleet structure (plant capacity, region, 0.5-degree cell, cell centre) is read; no `delta_dis` and no hydrology output. The geometry
(cells, regions, capacities, missing-cell mask) is never changed; only the hydrological field is simulated or randomised.

Statistic (declared before any run, never changed afterwards): T = R(ensemble-mean field), R = sum_r |sum_{i in r} P_i s_i| / sum_i P_i |s_i|.
One-sided Monte Carlo p = (1 + #{T* >= T}) / (B + 1).

Two independent null families (both condition on the observed spatial autocorrelation and keep the cross-member dependence):
  gaussian : parametric Gaussian field, exponential covariance fitted to the empirical semivariogram of the observed cell values
             (range, sill, nugget), separable member covariance taken from the observed 45 x 45 member covariance.
  msr      : Moran spectral randomization (Wagner & Dray 2015, "pair" procedure): Moran eigenvector coefficients rotated in pairs, with the SAME
             angle for every member, so member cross-correlations and the spectrum per pair are preserved exactly.

The statistic `R` is NOT linear (absolute values and a ratio); the identity below rests only on the field transformation: both nulls apply one linear
operator to all members, so the mean of the surrogate members equals the surrogate of the mean, and `R` is then evaluated once on that mean field. The large loops use that identity; `check_member_dependence` verifies it on the full 45-member matrices.

    python scripts/synthetic/m1_spatial_null.py pilot BRA <out_dir>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1_power_analysis as PA

SEED = 20261209
STAGE = {"dev": 0, "calib": 1, "val": 2, "final": 3}  # independent seed streams
NMEM = 45  # 3 GHM x 5 GCM x 3 SSP
GHM, GCM, SSP = np.meshgrid(np.arange(3), np.arange(5), np.arange(3), indexing="ij")
GHM, GCM, SSP = GHM.ravel(), GCM.ravel(), SSP.ravel()


class Geometry:
    """Fixed fleet geometry of one country: cells with value, regions, capacities (never modified by any simulation)."""

    def __init__(self, df: pd.DataFrame, missing_share: float = 0.0, seed: int = 0):
        cells = df.groupby("cell").agg(lat=("lat", "mean"), lon=("lon", "mean"))
        self.cells = cells
        codes = cells.index.to_numpy()
        self.n = len(cells)
        cid = pd.Series(np.arange(self.n), index=codes).reindex(df["cell"]).to_numpy()
        regs = np.unique(df["region"])
        a = np.zeros((self.n, len(regs)))
        np.add.at(a, (cid, np.searchsorted(regs, df["region"].to_numpy())), df["capacity_mw"].to_numpy())
        self.a = a  # cell x region capacity
        self.pcell = a.sum(1)
        self.regions = regs
        self.region_of_cell = regs[a.argmax(1)]
        lat, lon = np.radians(cells["lat"].to_numpy()), np.radians(cells["lon"].to_numpy())
        self.xy = 6371.0 * np.c_[lat, np.cos(lat.mean()) * lon]  # km, equirectangular
        self.valid = np.ones(self.n, bool)
        if missing_share > 0:  # fixed pattern: one contiguous patch plus scattered cells, decided once by `seed`
            r = np.random.default_rng(seed)
            c = self.xy[r.integers(self.n)]
            d = np.hypot(*(self.xy - c).T)
            self.valid[np.argsort(d)[: int(0.5 * missing_share * self.n)]] = False
            self.valid[r.random(self.n) < 0.5 * missing_share] = False
        self.a_eff = self.a * self.valid[:, None]
        self.p_eff = self.pcell * self.valid

    def dist(self, scale=(1.0, 1.0)) -> np.ndarray:
        xy = self.xy * np.asarray(scale)
        return np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])

    def stat(self, f: np.ndarray) -> np.ndarray:
        """R of cell fields `f` (..., cells); invalid cells carry nothing."""
        f = np.where(self.valid, f, 0.0)
        den = np.abs(f) @ self.p_eff
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.abs(f @ self.a_eff).sum(-1) / den

    def cancellation(self, f: np.ndarray) -> float:
        t = np.where(self.valid, f, 0.0) @ self.a_eff
        return float(1 - abs(t.sum()) / np.abs(t).sum())


# ---------------------------------------------------------------- generators (synthetic truth)
def _cov(d: np.ndarray, family: str, rng_km: float) -> np.ndarray:
    h = d / rng_km
    if family == "exp":
        return np.exp(-h)
    if family == "matern32":
        return (1 + np.sqrt(3) * h) * np.exp(-np.sqrt(3) * h)
    if family == "gauss":
        return np.exp(-(h**2))
    if family == "spherical":
        return np.where(h < 1, 1 - 1.5 * h + 0.5 * h**3, 0.0)
    raise ValueError(family)


def _draw(c: np.ndarray, rng, k: int = 1) -> np.ndarray:
    w, v = np.linalg.eigh(c + 1e-8 * np.eye(len(c)))
    return (v * np.sqrt(np.clip(w, 0, None))) @ rng.standard_normal((len(c), k))


def sar_field(g: Geometry, rng, rho: float = 0.9) -> np.ndarray:
    """Simultaneous autoregressive field (out-of-family generator): (I - rho W) x = e on a row-standardised k-nearest graph."""
    d = g.dist()
    w = np.zeros_like(d)
    nn = np.argsort(d, axis=1)[:, 1:6]
    np.put_along_axis(w, nn, 1.0, axis=1)
    w = (w + w.T) > 0
    w = w / w.sum(1, keepdims=True)
    x = np.linalg.solve(np.eye(g.n) - rho * w, rng.standard_normal(g.n))
    return (x - x.mean()) / x.std()


NULL_SCENARIOS = {  # name: (role, description, generator kwargs)
    "A_stationary_iso": ("dev", dict(family="exp", range_km=400)),
    "B_anisotropic": ("dev", dict(family="exp", range_km=600, scale=(1.0, 3.0))),
    "C_nonstationary": ("dev", dict(family="exp", range_km=400, trend=1.0, var_gradient=True)),
    "C1_trend_only": ("dev", dict(family="exp", range_km=400, trend=1.0)),
    "C2_variance_only": ("dev", dict(family="exp", range_km=400, var_gradient=True)),
    "D_multiscale_strong": ("dev", dict(family="exp", range_km=[150, 2000], mix=[0.4, 0.6])),
    "E_mask_missing": ("dev", dict(family="exp", range_km=400, missing=0.2)),
    "F_ensemble_members": ("dev", dict(family="exp", range_km=400, members=True)),
    # out-of-sample generators and autocorrelation parameters (never used while choosing the method)
    "V1_matern32_range1200": ("val", dict(family="matern32", range_km=1200)),
    "V2_gauss_range250": ("val", dict(family="gauss", range_km=250)),
    "V3_spherical_range800_aniso": ("val", dict(family="spherical", range_km=800, scale=(2.0, 1.0))),
    "V4_sar_rho0.9": ("val", dict(sar=0.9)),
    "V5_sar_rho0.97_mask_nonstat": ("val", dict(sar=0.97, missing=0.25, trend=0.8, var_gradient=True)),
    "V6_multiscale_members_aniso": ("val", dict(family="matern32", range_km=[300, 3000], mix=[0.5, 0.5], members=True, scale=(1.0, 2.0))),
}


def background(g: Geometry, kw: dict, rng) -> np.ndarray:
    """One (NMEM, cells) matrix of the background (no regional organisation); member dependence is factorial: GCM + GHM + SSP + idiosyncratic."""
    d = g.dist(kw.get("scale", (1.0, 1.0)))
    if "sar" in kw:
        gen = lambda k: np.stack([sar_field(g, rng, kw["sar"]) for _ in range(k)])  # noqa: E731
    else:
        rk = kw["range_km"]
        rks = rk if isinstance(rk, list) else [rk]
        mix = kw.get("mix", [1.0])
        c = sum(m * _cov(d, kw["family"], r) for m, r in zip(mix, rks, strict=True))
        gen = lambda k: _draw(c, rng, k).T  # noqa: E731
    if kw.get("members"):
        comp = {"gcm": gen(5), "ghm": gen(3), "ssp": gen(3), "idio": gen(NMEM)}
        x = (
            np.sqrt(0.45) * comp["gcm"][GCM]
            + np.sqrt(0.25) * comp["ghm"][GHM]
            + np.sqrt(0.10) * comp["ssp"][SSP]
            + np.sqrt(0.20) * comp["idio"]
        )
    else:
        base = gen(1)[0]
        x = base[None, :] + 0.10 * gen(NMEM)  # members of one field: tiny spread
    lat = (g.xy[:, 0] - g.xy[:, 0].mean()) / g.xy[:, 0].std()
    if kw.get("var_gradient"):
        x = x * np.exp(0.5 * lat)[None, :]
    if kw.get("trend"):
        x = x + kw["trend"] * lat[None, :]
    return x


def regional_effect(g: Geometry, effect: float, rng, kind: str = "signs") -> np.ndarray:
    """Cell-level regional organisation: regions alternate in sign (largest-capacity region first), magnitude `effect` in units of background SD."""
    cap = pd.Series(g.a.sum(0), index=g.regions).sort_values(ascending=False)
    sign = {r: (1.0 if i % 2 == 0 else -1.0) for i, r in enumerate(cap.index)}
    if kind == "partial":  # compensating only partly: negative regions carry half the magnitude
        sign = {r: (s if s > 0 else 0.5 * s) for r, s in sign.items()}
    ind = np.array([sign[r] for r in g.region_of_cell])
    lat_r = pd.Series(g.xy[:, 0]).groupby(g.region_of_cell).mean()
    aligned = np.array([1.0 if lat_r[r] >= lat_r.median() else -1.0 for r in g.region_of_cell])
    if kind == "aligned":  # sign set by the region's north-south position: collinear with a linear trend
        return effect * aligned
    if kind == "mixed":  # half aligned with the trend, half independent of it (same total magnitude)
        return effect * (aligned + ind) / np.sqrt(2)
    return effect * ind


# ---------------------------------------------------------------- null families
def fit_covariance(d: np.ndarray, v: np.ndarray, ranges=(100, 200, 400, 800, 1600, 3200, 6400), same: np.ndarray | None = None) -> tuple[float, float, float]:
    iu = np.triu_indices(len(v), 1)
    if same is not None:  # only pairs inside one region: offsets BETWEEN regions (the object of H1) cannot enter the fitted covariance
        iu = tuple(i[same[iu]] for i in iu)
    h, gam = d[iu], 0.5 * (v[:, None] - v[None, :])[iu] ** 2
    edges = np.quantile(h, np.linspace(0, 1, 13))
    idx = np.clip(np.digitize(h, edges[1:-1]), 0, 11)
    hb = np.array([h[idx == k].mean() for k in range(12)])
    gb = np.array([gam[idx == k].mean() for k in range(12)])
    best = (np.inf, 400.0, float(v.var()), 0.0)
    for r in ranges:
        x = 1 - np.exp(-hb / r)
        a = np.c_[x, np.ones_like(x)]
        coef, *_ = np.linalg.lstsq(a, gb, rcond=None)
        sill, nug = max(coef[0], 1e-9), max(coef[1], 0.0)
        err = float(((a @ np.array([sill, nug]) - gb) ** 2).sum())
        if err < best[0]:
            best = (err, float(r), float(sill), float(nug))
    return best[1], best[2], best[3]


class GaussianNull:
    name = "gaussian"
    within_region = False

    def __init__(self, g: Geometry, mean_field: np.ndarray):
        v = g.valid
        self.g, self.mu = g, mean_field[v].mean()
        d = g.dist()[np.ix_(v, v)]
        same = None
        if self.within_region:
            ro = g.region_of_cell[v]
            same = ro[:, None] == ro[None, :]
        self.rng_km, sill, nug = fit_covariance(d, mean_field[v], same=same)
        self.chol = np.linalg.cholesky(sill * np.exp(-d / self.rng_km) + (nug + 1e-8) * np.eye(v.sum()))

    def surrogates(self, b: int, rng) -> np.ndarray:
        out = np.zeros((b, self.g.n))
        out[:, self.g.valid] = self.mu + rng.standard_normal((b, self.chol.shape[0])) @ self.chol.T
        return out


class MsrNull:
    name = "msr"

    def __init__(self, g: Geometry, field: np.ndarray):
        v = g.valid
        d = g.dist()[np.ix_(v, v)]
        n = d.shape[0]
        # connectivity threshold = longest edge of the minimum spanning tree (graph guaranteed connected), weights 1 - (d/(2t))^2
        t = _mst_max_edge(d)
        w = np.clip(1 - (d / (2 * t)) ** 2, 0, None)
        np.fill_diagonal(w, 0)
        c = np.eye(n) - 1.0 / n
        lam, vec = np.linalg.eigh(c @ w @ c)
        keep = lam > 1e-9 * lam.max()  # positive spatial autocorrelation eigenvectors
        order = np.argsort(-lam[keep])
        self.vec = vec[:, keep][:, order]
        self.v, self.g = v, g
        self.mu = field[v].mean()
        self.coef = self.vec.T @ (field[v] - self.mu)
        self.resid = (field[v] - self.mu) - self.vec @ self.coef  # variation outside the retained eigenvectors: permuted over cells in each surrogate
        k = self.coef.size
        self.pairs = k // 2

    def surrogates(self, b: int, rng) -> np.ndarray:
        """Pair randomization: coefficients (a_{2j}, a_{2j+1}) rotated by a uniform angle. An odd leftover coefficient keeps its sign randomly flipped."""
        a = self.coef
        th = rng.uniform(0, 2 * np.pi, (b, self.pairs))
        c, s = np.cos(th), np.sin(th)
        a0, a1 = a[0 : 2 * self.pairs : 2], a[1 : 2 * self.pairs : 2]
        new = np.empty((b, a.size))
        new[:, 0 : 2 * self.pairs : 2] = c * a0 - s * a1
        new[:, 1 : 2 * self.pairs : 2] = s * a0 + c * a1
        if a.size % 2:
            new[:, -1] = a[-1] * rng.choice([-1.0, 1.0], b)
        out = np.zeros((b, self.g.n))
        res = self.resid[np.argsort(rng.random((b, self.resid.size)), axis=1)]
        out[:, self.v] = self.mu + new @ self.vec.T + res
        return out


def design(g: Geometry, degree: int) -> np.ndarray:
    """Polynomial trend design on the standardised cell coordinates (valid cells only)."""
    xy = g.xy[g.valid]
    x, y = ((xy - xy.mean(0)) / xy.std(0)).T
    cols = [np.ones_like(x)]
    if degree >= 1:
        cols += [x, y]
    if degree >= 2:
        cols += [x * x, x * y, y * y]
    return np.stack(cols, 1)


class MsrDetrendNull(MsrNull):
    """Y = mu(s) + sigma(s) Z(s): trend mu (polynomial OLS, linear operator H applied identically to all members), optional log-linear variance sigma,
    MSR of the standardised residual Z, surrogate Y* = mu + sigma Z*. mu and sigma stay FIXED in every surrogate: the null is 'regional organisation beyond
    the fitted trend and variance background' (interpretation 2), not 'all regional heterogeneity' (interpretation 1)."""

    degree = 1
    scale = False

    def __init__(self, g: Geometry, field: np.ndarray):
        v = g.valid
        x = design(g, self.degree)
        self.hat = x @ np.linalg.pinv(x)  # H: field -> fitted trend (valid cells)
        mu = self.hat @ field[v]
        res = field[v] - mu
        if self.scale:
            x1 = design(g, 1)
            lg = np.log(res**2 + 1e-6 * res.var())
            sig = np.sqrt(np.exp(x1 @ np.linalg.lstsq(x1, lg, rcond=None)[0]))
        else:
            sig = np.ones_like(res)
        z = res / sig
        sig = sig * z.std()  # Z has unit spread
        self.trend, self.sigma = mu, sig
        super().__init__(g, np.where(v, 0.0, 0.0) + _embed(g, z / z.std()))

    def surrogates(self, b: int, rng) -> np.ndarray:
        out = super().surrogates(b, rng)
        v = self.g.valid
        out[:, v] = self.trend + self.sigma * out[:, v]
        out[:, ~v] = 0.0
        return out


def _embed(g: Geometry, z: np.ndarray) -> np.ndarray:
    out = np.zeros(g.n)
    out[g.valid] = z
    return out


class MsrLin(MsrDetrendNull):
    name, degree, scale = "msr_lin", 1, False


class MsrQuad(MsrDetrendNull):
    name, degree, scale = "msr_quad", 2, False


class MsrLinScale(MsrDetrendNull):
    name, degree, scale = "msr_lin_scale", 1, True


class MsrQuadScale(MsrDetrendNull):
    name, degree, scale = "msr_quad_scale", 2, True


def trend_capture(g: Geometry, effect: np.ndarray, degree: int) -> float:
    """Share of the true regional effect (cell field, valid cells) removed by the trend step: ||H e||^2 / ||e||^2 (exact, H is linear)."""
    x = design(g, degree)
    e = effect[g.valid] - effect[g.valid].mean()
    he = x @ np.linalg.lstsq(x, e, rcond=None)[0]
    he = he - he.mean()
    return float((he**2).sum() / (e**2).sum())


def _mst_max_edge(d: np.ndarray) -> float:
    n = len(d)
    in_t, best, mx = np.zeros(n, bool), d[0].copy(), 0.0
    in_t[0] = True
    best[0] = np.inf
    for _ in range(n - 1):
        j = np.argmin(np.where(in_t, np.inf, best))
        mx = max(mx, best[j])
        in_t[j] = True
        best = np.minimum(best, d[j])
    return float(mx)


class GaussianWithinNull(GaussianNull):
    name = "gaussian_within"
    within_region = True


NULLS = {"gaussian": GaussianNull, "gaussian_within": GaussianWithinNull, "msr": MsrNull, "msr_lin": MsrLin, "msr_quad": MsrQuad, "msr_lin_scale": MsrLinScale, "msr_quad_scale": MsrQuadScale}


def mc_p(g: Geometry, field: np.ndarray, method: str, b: int, rng) -> tuple[float, float]:
    """(p, observed T). `field` is the observed ensemble-mean cell field."""
    nul = NULLS[method](g, field)
    obs = float(g.stat(field))
    tstar = g.stat(nul.surrogates(b, rng))
    return float((1 + np.sum(tstar >= obs)) / (b + 1)), obs


def check_member_dependence(g: Geometry, x: np.ndarray, rng) -> dict:
    """Cross-member correlation (across cells) of the observed members vs member surrogates made with ONE common MSR rotation vs independent rotations."""
    xc = x[:, g.valid] - x[:, g.valid].mean(1, keepdims=True)
    base = MsrNull(g, x.mean(0))
    pr = base.pairs
    co = base.vec.T @ xc.T  # retained coefficients x members
    th = rng.uniform(0, 2 * np.pi, pr)
    c, s = np.cos(th), np.sin(th)
    new = co.copy()
    new[0 : 2 * pr : 2] = c[:, None] * co[0 : 2 * pr : 2] - s[:, None] * co[1 : 2 * pr : 2]
    new[1 : 2 * pr : 2] = s[:, None] * co[0 : 2 * pr : 2] + c[:, None] * co[1 : 2 * pr : 2]
    common = (base.vec @ new).T
    indep = np.stack([_independent_member(base, xc[m], rng) for m in range(len(xc))])
    # reference: observed members restricted to the retained eigenvectors (the part both surrogates act on)
    ref = (base.vec @ co).T
    iu = np.triu_indices(len(xc), 1)
    cr = np.corrcoef(ref)[iu]
    return {
        "mean_abs_corr_observed_retained": float(np.abs(cr).mean()),
        "max_abs_diff_common_rotation": float(np.abs(np.corrcoef(common)[iu] - cr).max()),
        "max_abs_diff_independent_rotations": float(np.abs(np.corrcoef(indep)[iu] - cr).max()),
        "mean_abs_corr_common": float(np.abs(np.corrcoef(common)[iu]).mean()),
        "mean_abs_corr_independent": float(np.abs(np.corrcoef(indep)[iu]).mean()),
    }


def _independent_member(base: MsrNull, xc_m: np.ndarray, rng) -> np.ndarray:
    co = base.vec.T @ xc_m
    th = rng.uniform(0, 2 * np.pi, base.pairs)
    c, s = np.cos(th), np.sin(th)
    new = co.copy()
    new[0 : 2 * base.pairs : 2] = c * co[0 : 2 * base.pairs : 2] - s * co[1 : 2 * base.pairs : 2]
    new[1 : 2 * base.pairs : 2] = s * co[0 : 2 * base.pairs : 2] + c * co[1 : 2 * base.pairs : 2]
    return base.vec @ new


# ---------------------------------------------------------------- replicate drivers
def load_geometry(iso: str, missing: float = 0.0, seed: int = 1) -> Geometry:
    import yaml

    from geofrea.core import paths as core_paths

    repo = Path(__file__).resolve().parents[2]
    name = yaml.safe_load((repo / "config" / "countries.yaml").read_text(encoding="utf-8"))[iso]["gem_country_name"]
    df = PA.structure(iso, name, core_paths.fetched_raw("gem", "").parent)
    return Geometry(df, missing, seed)


def one_null_rep(g: Geometry, kw: dict, method: str, b: int, rng) -> tuple[float, float]:
    x = background(g, kw, rng)
    return mc_p(g, x.mean(0), method, b, rng)


def one_alt_rep(g: Geometry, kw: dict, effect: float, kind: str, method: str, b: int, rng) -> tuple[float, float, float]:
    x = background(g, kw, rng)
    sd = x[:, g.valid].std()
    f = x.mean(0) + regional_effect(g, effect, rng, kind) * sd
    p, obs = mc_p(g, f, method, b, rng)
    return p, obs, g.cancellation(f)


def pilot(iso: str, out: Path, reps: int = 10, b: int = 999) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for method in NULLS:
        for idx, (name, (role, kw)) in enumerate(NULL_SCENARIOS.items()):
            g = load_geometry(iso, kw.get("missing", 0.0))
            t0 = time.perf_counter()
            ps = [one_null_rep(g, kw, method, b, np.random.default_rng([SEED, STAGE["dev"], idx, r]))[0] for r in range(reps)]
            sec = (time.perf_counter() - t0) / reps
            rows.append({"country": iso, "method": method, "scenario": name, "reps": reps, "B": b, "sec_per_rep": sec, "rej_rate_pilot": float(np.mean(np.array(ps) < 0.05))})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv(out / "pilot.csv", index=False)


if __name__ == "__main__":
    if sys.argv[1] == "pilot":
        pilot(sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 10)
