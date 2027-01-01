// Every key used by a template must exist in every language file; a missing key is an error.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export function templateKeys(layoutsDir) {
  const keys = new Set();
  const walk = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) walk(p);
      else for (const m of readFileSync(p, "utf8").matchAll(/\bi18n\s+"([^"]+)"/g)) keys.add(m[1]);
    }
  };
  walk(layoutsDir);
  return keys;
}

export function fileKeys(path) {
  const keys = new Set();
  for (const line of readFileSync(path, "utf8").split(/\r?\n/)) {
    const m = line.match(/^([A-Za-z0-9_.-]+):\s*(\S.*)?$/);
    if (m) keys.add(m[1]);
  }
  return keys;
}

export function missingKeys(webDir) {
  const used = templateKeys(join(webDir, "layouts"));
  const out = [];
  for (const f of readdirSync(join(webDir, "i18n")).filter((n) => n.endsWith(".yaml"))) {
    const have = fileKeys(join(webDir, "i18n", f));
    for (const k of used) if (!have.has(k)) out.push(`${f}: ${k}`);
  }
  return out;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const webDir = process.argv[2] ? resolve(process.argv[2]) : resolve(dirname(fileURLToPath(import.meta.url)), "..");
  const missing = missingKeys(webDir);
  if (missing.length) {
    console.error("missing translation keys:\n" + missing.join("\n"));
    process.exit(1);
  }
  console.log("i18n: every template key exists in every language");
}
