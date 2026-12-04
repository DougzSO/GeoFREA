"""Action 9 pre-move backup: copy every source of the plan to <backup_dir>/<path relative to DOUTORADO>, verify sha256 of the copy
against the plan. Never deletes or overwrites; stops at the first failure. Usage: python -I acao9_backup.py <plan_dir> <backup_dir>"""
import csv, hashlib, shutil, sys, json
from pathlib import Path
plan, bk = Path(sys.argv[1]), Path(sys.argv[2]); root = Path("D:/Douglas/DOUTORADO")
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
rows = list(csv.DictReader(open(plan / "plano_acao9.csv", encoding="utf-8")))
log = []
for i, r in enumerate(rows, 1):
    s = Path(r["src"]); d = bk / s.relative_to(root)
    if d.exists(): sys.exit(f"STOP: backup target exists {d}")
    if sha(s) != r["sha256"]: sys.exit(f"STOP: source hash changed {s}")
    d.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(s, d)
    if sha(d) != r["sha256"]: sys.exit(f"STOP: backup hash differs {d}")
    log.append(dict(src=r["src"], backup=str(d), sha256=r["sha256"], bytes=int(r["bytes"])))
    if i % 500 == 0: print(i, "of", len(rows), flush=True)
json.dump(log, open(bk / "BACKUP.json", "w"), indent=1)
print(f"backup OK: {len(log)} files, {sum(x['bytes'] for x in log)/1e9:.3f} GB, all sha256 verified -> {bk}")
