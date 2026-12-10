"""OQ-128 third family: Arthur's resampling at constant Moran's I (Arthur, Geographical Analysis, DOI 10.1111/gean.12417; arXiv 2401.05728),
implemented from its Appendix A on the fixed fleet geometry. Synthetic fields only.

Fidelity to the paper (permutation variant, Appendix A.1):
  * marginal distribution preserved exactly (surrogate = permutation of the observed cell values);
  * I_target = Moran's I of the observed surface, I = N/|W| * sum_ij w_ij z_i z_j / sum_i z_i^2, W queen contiguity, row-standardised (Eq. 3);
  * Algorithm 2 (pre-freezing) from a random permutation: greedy swaps that do not decrease I until I > 2 I_target, or until N proposals fail to raise
    I by more than eta; then Algorithm 1: greedy swaps accepted when dE = dI (2 (I_target - I) - dI) >= 0, until |I_target - I| <= epsilon.
  * the incremental swap formulas use the exact dense algebra  dS = d (u_a - u_b + v_a - v_b) - d^2 (w_ab + w_ba),  d = z_b - z_a,
    u = W z, v = W' z  (same quantity as the paper's update of the lagged vectors).
Differences, all documented in the report: (i) proposals are drawn in batches of K and the FIRST acceptable one is applied, which is the same law as
drawing them one by one; (ii) a proposal cap per surrogate (CAP) turns a non-convergent run into a recorded failure instead of a loop;
(iii) eta and epsilon are fixed before any run (ETA = 1e-3 as in the paper's Fig. 9 right panel, EPS = 1e-3 as in Fig. 12); (iv) isolated cells of the
queen graph keep a zero weight row and take part in the permutation (the cells are never removed or filled).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1_spatial_null as N

ETA, EPS, K, CAP = 1e-3, 1e-3, 64, 200_000
OFFS = {
    "queen": [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)],
    "rook": [(-1, 0), (0, -1), (0, 1), (1, 0)],
}


def grid_weights(g: N.Geometry, kind: str = "queen") -> tuple[np.ndarray, dict]:
    """Row-standardised contiguity matrix on the VALID 0.5-degree cells (cells are never filled). Returns (W, diagnostics)."""
    codes = g.cells.index.to_numpy()[g.valid]
    ij = [tuple(int(t) for t in c.split("_")) for c in codes]
    pos = {c: k for k, c in enumerate(ij)}
    n = len(ij)
    w = np.zeros((n, n))
    if kind.startswith("knn"):  # sensitivity only, NOT in the paper: k nearest valid cells by distance, symmetrised
        d = g.dist()[np.ix_(g.valid, g.valid)]
        nn = np.argsort(d, axis=1)[:, 1 : int(kind[3:]) + 1]
        np.put_along_axis(w, nn, 1.0, axis=1)
        w = np.maximum(w, w.T)
    else:
        for k, (i, j) in enumerate(ij):
            for di, dj in OFFS[kind]:
                m = pos.get((i + di, j + dj))
                if m is not None:
                    w[k, m] = 1.0
    deg = w.sum(1)
    comp = _components(w)
    cap = g.p_eff[g.valid]
    rs = w.sum(1, keepdims=True)
    w = np.divide(w, rs, out=np.zeros_like(w), where=rs > 0)
    reg = g.region_of_cell[g.valid]
    cells_per_region = np.array([(reg == r).sum() for r in np.unique(reg)])
    return w, {
        "kind": kind,
        "n_cells": n,
        "isolated_cells": int((deg == 0).sum()),
        "capacity_share_isolated": float(cap[deg == 0].sum() / cap.sum()),
        "components": int(len(np.unique(comp))),
        "largest_component_cells": int(np.bincount(comp).max()),
        "mean_neighbours": float(deg.mean()),
        "min_neighbours_nonisolated": int(deg[deg > 0].min()) if (deg > 0).any() else 0,
        "regions": int(len(cells_per_region)),
        "regions_with_le2_cells": int((cells_per_region <= 2).sum()),
    }


def _components(a: np.ndarray) -> np.ndarray:
    n = len(a)
    lab = -np.ones(n, int)
    c = 0
    for s in range(n):
        if lab[s] >= 0:
            continue
        st = [s]
        lab[s] = c
        while st:
            u = st.pop()
            for v in np.flatnonzero(a[u] > 0):
                if lab[v] < 0:
                    lab[v] = c
                    st.append(v)
        c += 1
    return lab


def moran(w: np.ndarray, x: np.ndarray) -> float:
    z = x - x.mean()
    ss = z @ z
    return float(len(x) / w.sum() * (z @ (w @ z)) / ss) if ss > 0 else float("nan")


class _State:
    def __init__(self, w: np.ndarray, x: np.ndarray):
        self.w, self.wt = w, np.ascontiguousarray(w.T)
        self.n = len(x)
        self.z = x - x.mean()
        self.u, self.v = w @ self.z, self.wt @ self.z
        self.ss = self.z @ self.z
        self.c = self.n / w.sum() / self.ss
        self.s = float(self.z @ self.u)

    @property
    def i(self) -> float:
        return self.c * self.s

    def propose(self, rng) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        a = rng.integers(self.n, size=K)
        b = (a + rng.integers(1, self.n, size=K)) % self.n  # b != a
        d = self.z[b] - self.z[a]
        ds = d * (self.u[a] - self.u[b] + self.v[a] - self.v[b]) - d * d * (self.w[a, b] + self.w[b, a])
        return a, b, self.c * ds

    def apply(self, a: int, b: int, di: float) -> None:
        d = self.z[b] - self.z[a]
        self.u += d * (self.w[:, a] - self.w[:, b])
        self.v += d * (self.w[a, :] - self.w[b, :])
        self.z[a], self.z[b] = self.z[b], self.z[a]
        self.s += di / self.c


def arthur_surrogate(w: np.ndarray, x: np.ndarray, i_target: float, rng, eta: float = ETA, eps: float = EPS) -> tuple[np.ndarray, dict]:
    """One surrogate of `x` at Moran's I = i_target (permutation variant). Returns the surrogate values and convergence info."""
    st = _State(w, x[rng.permutation(len(x))])
    props = 0
    # Algorithm 2 (pre-freezing)
    i_old, since = st.i, 0
    while st.i <= 2 * i_target and props < CAP:
        a, b, di = st.propose(rng)
        ok = np.flatnonzero(di >= 0)
        used = (ok[0] + 1) if ok.size else K
        props += used
        since += used
        if ok.size:
            st.apply(a[ok[0]], b[ok[0]], di[ok[0]])
        if since >= st.n:
            if st.i - i_old <= eta:
                break
            i_old, since = st.i, 0
    pre_i = st.i
    # Algorithm 1 (constant Moran's I)
    while abs(i_target - st.i) > eps and props < CAP:
        a, b, di = st.propose(rng)
        de = di * (2 * (i_target - st.i) - di)
        ok = np.flatnonzero(de >= 0)
        used = (ok[0] + 1) if ok.size else K
        props += used
        if ok.size:
            st.apply(a[ok[0]], b[ok[0]], di[ok[0]])
    z = st.z + x.mean()
    return z, {"converged": bool(abs(i_target - st.i) <= eps), "i_final": st.i, "pre_i": pre_i, "proposals": props}


def arthur_p(g: N.Geometry, w: np.ndarray, field: np.ndarray, b: int, rng) -> tuple[float, float, dict]:
    """One-sided p of T = R(field) against B surrogates at constant Moran's I. `field` is the ensemble-mean cell field."""
    v = g.valid
    x = field[v]
    it = moran(w, x)
    obs = float(g.stat(field))
    tstar = np.empty(b)
    info = {"converged": 0, "i_gap": [], "proposals": 0, "surrogates": []}
    for k in range(b):
        s, inf = arthur_surrogate(w, x, it, rng)
        full = np.zeros(g.n)
        full[v] = s
        tstar[k] = g.stat(full)
        info["converged"] += inf["converged"]
        info["i_gap"].append(inf["i_final"] - it)
        info["proposals"] += inf["proposals"]
        if k < 5:
            info["surrogates"].append(s)
    info.update(i_target=it, frac_converged=info["converged"] / b, tstar=tstar)
    return float((1 + np.sum(tstar >= obs)) / (b + 1)), obs, info
