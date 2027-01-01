// Copies a bundle into web/bundle (ignored by Git), where Hugo reads it as `data/`.
// Usage: node scripts/use_bundle.mjs synthetic | node scripts/use_bundle.mjs <path-to-bundle>
import { cpSync, rmSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const arg = process.argv[2];
if (!arg) {
  console.error("usage: use_bundle.mjs synthetic | <path-to-bundle>");
  process.exit(2);
}
const source = arg === "synthetic" ? join(root, "synthetic_bundle") : resolve(arg);
if (!existsSync(join(source, "registry.json"))) {
  console.error(`no registry.json in ${source}`);
  process.exit(1);
}
const target = join(root, "bundle");
rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
cpSync(source, target, { recursive: true });
console.log(`bundle ready: ${source} -> ${target}`);
