// Checks a bundle folder against web/bundle.lock.json: same version, same file set, same SHA-256 for every file.
// Usage: node scripts/verify_lock.mjs <bundle-dir> [lock-file]. Exit 1 on any difference.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

export function lockProblems(dir, lockFile = join(here, "..", "bundle.lock.json")) {
  const lock = JSON.parse(readFileSync(lockFile, "utf8"));
  const problems = [];
  const manifestPath = join(dir, "manifest.json");
  if (!existsSync(manifestPath)) return ["no manifest.json in the bundle"];
  const version = JSON.parse(readFileSync(manifestPath, "utf8")).bundle_version;
  if (version !== lock.bundle_version) problems.push(`version ${version} is not the locked ${lock.bundle_version}`);
  const found = new Set(readdirSync(dir));
  for (const [name, sha] of Object.entries(lock.files)) {
    if (!found.has(name)) { problems.push(`missing file ${name}`); continue; }
    const actual = createHash("sha256").update(readFileSync(join(dir, name))).digest("hex");
    if (actual !== sha) problems.push(`hash differs for ${name}`);
  }
  for (const name of found) if (!(name in lock.files)) problems.push(`file not in the lock: ${name}`);
  return problems;
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) {
  const dir = process.argv[2];
  if (!dir) { console.error("usage: verify_lock.mjs <bundle-dir> [lock-file]"); process.exit(2); }
  const problems = lockProblems(resolve(dir), process.argv[3] ? resolve(process.argv[3]) : undefined);
  if (problems.length) { for (const p of problems) console.error(p); process.exit(1); }
  console.log("bundle matches the lock");
}
