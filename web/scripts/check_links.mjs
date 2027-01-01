// Every internal link and asset reference of the built site must resolve to a file.
// Usage: node scripts/check_links.mjs <public-dir> <base-path: "/" or "/GeoFREA/">
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { join, resolve } from "node:path";

export function brokenLinks(dir, base) {
  const bad = [];
  const pages = [];
  let checked = 0;
  const walk = (d) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) walk(p);
      else if (p.endsWith(".html")) pages.push(p);
    }
  };
  walk(dir);
  for (const page of pages) {
    const html = readFileSync(page, "utf8");
    for (const m of html.matchAll(/\b(?:href|src)=(?:"([^"]*)"|'([^']*)'|([^\s>]+))/g)) {
      checked += 1;
      const u = (m[1] ?? m[2] ?? m[3]).replace(/[#?].*$/, "");
      if (!u || /^(https?:|mailto:|data:|\/\/)/.test(u)) continue;
      if (!u.startsWith("/")) { bad.push(`${page}: relative link ${u}`); continue; }
      if (!u.startsWith(base)) { bad.push(`${page}: outside base ${u}`); continue; }
      const rel = u.slice(base.length);
      const t = join(dir, rel);
      const ok = existsSync(t) && (statSync(t).isFile() || existsSync(join(t, "index.html")));
      if (!ok) bad.push(`${page}: ${u}`);
    }
  }
  return { pages: pages.length, checked, bad };
}

if (process.argv[1] && resolve(process.argv[1]).endsWith("check_links.mjs")) {
  const [dir, base] = process.argv.slice(2);
  const { pages, checked, bad } = brokenLinks(resolve(dir), base);
  if (bad.length) { console.error(bad.join("\n")); process.exit(1); }
  console.log(`links: ${pages} pages, ${checked} references, all internal links resolve under ${base}`);
}
