"""Action 9, PLAN ONLY (v2, 2026-12-04). Moves nothing.
Groups: b -> GeoFREA_data/reference_v1_1 (root documented in vereditos_303_305.md section 4);
        c, e -> _arquivo_GeoFREA/v1/data; n (official notes outside v2/, notas_fora_v2.csv) -> _arquivo_GeoFREA/v1/notas.
Staleness: a row whose source size differs from the plan or whose mtime is after the plan is EXCLUDED (live file regenerated
after the plan; moving it would destroy a current result) and listed in excluidos_acao9.csv; it is not silently dropped.
Usage: python -I acao9_plano_v2.py <plan_csv> <notes_csv> <data_dir> <doutorado_root> <out_dir>"""
import csv, hashlib, json, shutil, sys, datetime as dt
from pathlib import Path

plan_csv, notes_csv, data, root, out = (Path(a) for a in sys.argv[1:6]); out.mkdir(parents=True, exist_ok=True)
PLAN_TIME = plan_csv.stat().st_mtime
REF_ROOT = data / "reference_v1_1"            # documented: GeoFREA_data/reference_v1_1/<ISO>/<phase>/
ARCH = root / "_arquivo_GeoFREA"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


res, probs, excl, seen = [], [], [], set()


def take(rule, src, dst, expect_size=None, expect_sha=None, check_mtime=True):
    if not src.is_file(): probs.append(("source_missing", str(src), "")); return
    s = src.stat()
    if expect_size is not None and s.st_size != expect_size:
        excl.append((rule, str(src), f"size {s.st_size} != planned {expect_size} (live file changed after the plan)")); return
    if check_mtime and s.st_mtime > PLAN_TIME:
        excl.append((rule, str(src), "mtime after the plan (regenerated after the plan)")); return
    if dst.exists(): probs.append(("collision_with_existing", str(src), str(dst)))
    if str(dst).lower() in seen: probs.append(("collision_in_plan", str(src), str(dst)))
    seen.add(str(dst).lower())
    h = sha(src)
    if expect_sha and h != expect_sha.lower(): probs.append(("sha_differs_from_official_list", str(src), h)); return
    res.append(dict(rule=rule, src=str(src), dst=str(dst), bytes=s.st_size, sha256=h))


for r in csv.DictReader(open(plan_csv, encoding="utf-8-sig")):
    if r["tipo"] != "arquivo" or r["regra"] not in ("b", "c", "e"): continue
    d = r["destino"]
    if d.startswith("_arquivo_GeoFREA/"): dst = root / d
    elif d.startswith("reference_v1_1/"): dst = data / d
    else: probs.append(("destination_root_unknown", r["origem"], d)); continue
    take(r["regra"], data / r["origem"], dst, int(r["tamanho_bytes"]))

for r in csv.DictReader(open(notes_csv, encoding="utf-8-sig")):
    o = r["origem"].replace("\\", "/"); d = r["destino"].replace("\\", "/")
    if not (o.startswith("_notas_geofrea/") and not o.startswith("_notas_geofrea/v2/") and d.startswith("_arquivo_GeoFREA/v1/notas/")):
        probs.append(("notes_row_outside_official_scope", o, d)); continue
    take("n", root / o, root / d, int(r["tamanho_bytes"]), r["sha256"], check_mtime=False)

total = sum(x["bytes"] for x in res)
free = shutil.disk_usage(str(root)).free
if free < 2.5 * total: probs.append(("insufficient_space_for_backup_plus_move", f"free={free}", f"need~{int(2.5*total)}"))

with open(out / "plano_acao9.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, ["rule", "src", "dst", "bytes", "sha256"]); w.writeheader(); w.writerows(res)
with open(out / "problemas_acao9.csv", "w", newline="", encoding="utf-8") as f: csv.writer(f).writerows([("kind", "origem", "detail"), *probs])
with open(out / "excluidos_acao9.csv", "w", newline="", encoding="utf-8") as f: csv.writer(f).writerows([("rule", "src", "reason"), *excl])
(out / "rollback_acao9.ps1").write_text("# rollback: moves each destination back to its source (only if the source path is free)\n" + "\n".join(
    f"if ((Test-Path -LiteralPath '{x['dst']}') -and -not (Test-Path -LiteralPath '{x['src']}')) {{ New-Item -ItemType Directory -Force (Split-Path '{x['src']}') | Out-Null; Move-Item -LiteralPath '{x['dst']}' -Destination '{x['src']}' }}" for x in res), encoding="utf-8")
by = {}
for x in res: by.setdefault(x["rule"], [0, 0]); by[x["rule"]][0] += 1; by[x["rule"]][1] += x["bytes"]
json.dump(dict(status="DRAFT", created=dt.datetime.now().isoformat(timespec="seconds"), items=len(res), total_bytes=total, by_rule=by, excluded=len(excl), problems=len(probs)),
          open(out / "MOVED.draft.json", "w"), indent=1)
print(f"items {len(res)}, GB {total/1e9:.3f}, by rule {by}, excluded {len(excl)}, problems {len(probs)}, free GB {free/1e9:.0f}")
sys.exit(1 if probs else 0)
