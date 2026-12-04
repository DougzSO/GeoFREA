"""Action 8 (v2, 2026-12-04): read-only coherence audit of every table (csv/parquet, recursive) across
countries and scales. Scale = phase folder suffix `__0p1deg` (legacy layout); no suffix = 0p05deg.
Writes only under <out_dir>. Never modifies a number. Equal column names are NOT claimed as equal physical units.
Usage: python -I acao8_coerencia_v2.py <data_dir> <out_dir>"""
import collections, csv, json, re, sys
from pathlib import Path
import pandas as pd
import pyarrow.parquet as pq

data, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
ISOS = ("BRA", "IND", "PRT")
SC_SFX = "__0p1deg"
TABLE_EXT = (".csv", ".parquet")
tok = re.compile(r"\b(BRA|IND|PRT)\b|(?<=_)(BRA|IND|PRT)(?=_|\.)")
unit = re.compile(r"(_usd|_mw|_gw|_mwh|_gwh|_kw|_km2|_m2|_pct|_percent|_fraction|_share|_mps|_w_m2|_k|_c|_mm)\b", re.I)


def norm_key(rel: str, iso: str) -> str:
    return re.sub(iso, "<ISO>", rel).replace("__0p1deg", "").replace("__0p05deg", "")


def kind(dt: str) -> str:
    d = dt.lower()
    if "int" in d or "float" in d or "double" in d or "decimal" in d: return "numeric"
    if "bool" in d: return "bool"
    if "date" in d or "time" in d: return "time"
    return "text"


def scan(p: Path):
    """Return dict(cols, kinds, rows, allnan) or dict(err=...). Bounded memory."""
    try:
        if p.suffix == ".parquet":
            pf = pq.ParquetFile(p)
            sch = pf.schema_arrow
            cols = tuple(sch.names); kinds = {n: kind(str(t)) for n, t in zip(sch.names, sch.types)}
            rows = pf.metadata.num_rows; allnan = []
            if rows:
                first = next(pf.iter_batches(batch_size=50000)).to_pandas()
                allnan = [c for c in cols if first[c].isna().all()] if rows <= 50000 else \
                    [c for c in cols if first[c].isna().all()]  # first batch only; flagged as 'first 50k rows'
            return dict(cols=cols, kinds=kinds, rows=rows, allnan=allnan, sample=min(rows, 50000))
        head = pd.read_csv(p, nrows=50000, low_memory=False)
        with open(p, "rb") as fh: rows = max(sum(1 for _ in fh) - 1, 0)
        kinds = {c: kind(str(t)) for c, t in head.dtypes.items()}
        allnan = [c for c in head.columns if len(head) and head[c].isna().all()]
        return dict(cols=tuple(head.columns), kinds=kinds, rows=rows, allnan=allnan, sample=len(head))
    except Exception as e:  # unreadable / empty file
        return dict(err=f"{type(e).__name__}: {str(e)[:100]}")


T = {}  # (phase, key, iso, scale) -> info + path
for iso in ISOS:
    root = data / "outputs" / iso
    for ph in sorted(x for x in root.iterdir() if x.is_dir()):
        scale = "0p1deg" if ph.name.endswith(SC_SFX) else "0p05deg"
        phase = ph.name.replace(SC_SFX, "")
        for f in sorted(ph.rglob("*")):
            if f.is_file() and f.suffix in TABLE_EXT:
                rel = f.relative_to(ph).as_posix()
                info = scan(f); info["path"] = str(f)
                T[(phase, norm_key(rel, iso), iso, scale)] = info

F = []
def add(sev, kind_, phase, key, detail, cls=""):
    F.append(dict(severity=sev, kind=kind_, phase=phase, key=key, detail=detail, classification=cls))

groups = collections.defaultdict(dict)
for (ph, key, iso, sc), v in T.items(): groups[(ph, key)][(iso, sc)] = v

for (ph, key), g in sorted(groups.items()):
    # per-table health
    for (iso, sc), v in g.items():
        if "err" in v: add("FAIL", "unreadable_or_empty_file", ph, key, f"{iso} {sc}: {v['err']} [{v['path']}]")
        elif v["rows"] == 0: add("WARN", "empty_table", ph, key, f"{iso} {sc} [{v['path']}]")
        elif v["allnan"]: add("WARN", "all_nan_columns", ph, key, f"{iso} {sc} (sample {v['sample']} rows): {','.join(v['allnan'][:8])}")
    ok = {k: v for k, v in g.items() if "err" not in v}
    for sc in ("0p05deg", "0p1deg"):  # across countries, same scale
        cols = {i: ok[(i, sc)]["cols"] for i in ISOS if (i, sc) in ok}
        if len(set(cols.values())) > 1:
            base = collections.Counter(cols.values()).most_common(1)[0][0]
            det = "; ".join(f"{i}: +{sorted(set(c)-set(base))[:5]} -{sorted(set(base)-set(c))[:5]}" for i, c in cols.items() if c != base)
            add("FAIL", "column_mismatch_countries", ph, key, f"{sc}: {det}")
        kd = {i: tuple(sorted(ok[(i, sc)]["kinds"].items())) for i in ISOS if (i, sc) in ok and len(set(cols.values())) == 1}
        if len(set(kd.values())) > 1: add("WARN", "dtype_kind_differs_countries", ph, key, f"{sc}: " + str(sorted(kd)))
        miss = [i for i in ISOS if (i, sc) not in g]
        if 0 < len(miss) < len(ISOS): add("INFO", "table_missing_in_country", ph, key, f"{sc}: absent in {','.join(miss)}", "needs_classification")
    for i in ISOS:  # across scales, same country
        a, b = ok.get((i, "0p05deg")), ok.get((i, "0p1deg"))
        if a and b and a["cols"] != b["cols"]:
            add("FAIL", "column_mismatch_scales", ph, key, f"{i}: only-0p05 {sorted(set(a['cols'])-set(b['cols']))[:5]} only-0p1 {sorted(set(b['cols'])-set(a['cols']))[:5]}")
        if a and not b and any(sc == "0p1deg" for (_, _, _, sc) in T if _ == ph) is False: pass
    toks = {i: frozenset(m.group(1).lower() for c in ok[(i, "0p05deg")]["cols"] for m in [unit.search(c)] if m) for i in ISOS if (i, "0p05deg") in ok}
    if len(set(toks.values())) > 1: add("WARN", "unit_tokens_differ", ph, key, str({i: sorted(t) for i, t in toks.items()}))

# phase x country x scale availability (tables count)
cnt = collections.Counter((ph, iso, sc) for (ph, key, iso, sc) in T)
phases = sorted({k[0] for k in cnt})
matrix = [dict(phase=ph, **{f"{i}_{sc}": cnt.get((ph, i, sc), 0) for i in ISOS for sc in ("0p05deg", "0p1deg")}) for ph in phases]
for m in matrix:
    for sc in ("0p05deg", "0p1deg"):
        vals = {i: m[f"{i}_{sc}"] for i in ISOS}
        if len(set(vals.values())) > 1: add("INFO", "table_count_differs_countries", m["phase"], "", f"{sc}: {vals}", "needs_classification")

# F1b audit report text flags
for iso in ISOS:
    for f in (data / "outputs" / iso / "data_quality_audit").rglob("*"):
        if f.is_file() and f.suffix in (".txt", ".md", ".json", ".log"):
            for ln in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if re.search(r"(?i)outside|out of range|out-of-range|\bFAIL|implausible|violat", ln):
                    add("WARN", "f1b_sanity_flag", "data_quality_audit", f.name, f"{iso}: {ln.strip()[:200]}")

with open(out / "acao8_findings.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, ["severity", "kind", "phase", "key", "detail", "classification"]); w.writeheader(); w.writerows(F)
with open(out / "acao8_matrix.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, list(matrix[0])); w.writeheader(); w.writerows(matrix)
with open(out / "acao8_tables_inventory.csv", "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh); w.writerow(["phase", "key", "iso", "scale", "rows", "ncols", "error", "path"])
    for (ph, key, iso, sc), v in sorted(T.items()): w.writerow([ph, key, iso, sc, v.get("rows", ""), len(v.get("cols", ())), v.get("err", ""), v["path"]])
c = collections.Counter((x["severity"], x["kind"]) for x in F)
summary = dict(tables_scanned=len(T), by_country_scale={f"{i}_{s}": sum(1 for k in T if k[2] == i and k[3] == s) for i in ISOS for s in ("0p05deg", "0p1deg")},
               findings=len(F), by_kind={f"{a}:{b}": n for (a, b), n in sorted(c.items())},
               note="Equal column names are not evidence of equal physical units; no numeric harmonization was performed.")
(out / "acao8_resumo.json").write_text(json.dumps(summary, indent=1), encoding="utf-8"); print(json.dumps(summary, indent=1))
sys.exit(1 if any(k[0] == "FAIL" for k in c) else 0)
