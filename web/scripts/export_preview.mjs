// Writes the files of the preview repository (site source + synthetic bundle + Pages workflow) to an empty folder.
// Usage: node scripts/export_preview.mjs <empty-target-dir>
import { cpSync, existsSync, mkdirSync, readdirSync, copyFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const target = resolve(process.argv[2] ?? "");
if (!process.argv[2]) { console.error("usage: export_preview.mjs <empty-target-dir>"); process.exit(2); }
if (existsSync(target) && readdirSync(target).length) { console.error(`${target} is not empty`); process.exit(1); }
mkdirSync(join(target, ".github", "workflows"), { recursive: true });
for (const n of ["hugo.toml", "package.json", "versions.json", "i18n", "layouts", "assets", "static", "content", "synthetic_bundle", "scripts", "tests"]) {
  cpSync(join(web, n), join(target, n), { recursive: true, filter: (src) => !src.endsWith("export_preview.mjs") });
}
copyFileSync(join(web, "preview", "pages.yml"), join(target, ".github", "workflows", "pages.yml"));
copyFileSync(join(web, "..", "LICENSE"), join(target, "LICENSE"));
copyFileSync(join(web, "preview", "PREVIEW_README.md"), join(target, "README.md"));
writeFileSync(join(target, ".gitattributes"), "* text=auto eol=lf\n*.f32 binary\n*.i32 binary\n*.webp binary\n");
writeFileSync(join(target, ".gitignore"), "/public/\n/resources/\n/bundle/\n/.hugo_build.lock\n/node_modules/\n");
console.log(`preview repository files written to ${target}`);
