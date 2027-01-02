import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { lockProblems } from "../scripts/verify_lock.mjs";

const sha = (s) => createHash("sha256").update(s).digest("hex");
function make(files, version = "v-test") {
  const dir = mkdtempSync(join(tmpdir(), "bundle-"));
  writeFileSync(join(dir, "manifest.json"), JSON.stringify({ bundle_version: version }));
  for (const [n, c] of Object.entries(files)) writeFileSync(join(dir, n), c);
  const lock = join(dir, "..", `lock-${Date.now()}-${Math.random()}.json`);
  const all = { "manifest.json": sha(JSON.stringify({ bundle_version: version })), a: sha("A") };
  writeFileSync(lock, JSON.stringify({ bundle_version: "v-test", files: all }));
  return { dir, lock };
}

test("a bundle equal to the lock passes", () => {
  const { dir, lock } = make({ a: "A" });
  assert.deepEqual(lockProblems(dir, lock), []);
});
test("a wrong hash stops the deployment", () => {
  const { dir, lock } = make({ a: "B" });
  assert.deepEqual(lockProblems(dir, lock), ["hash differs for a"]);
});
test("a missing file, an extra file and another version are reported", () => {
  const miss = make({});
  assert.deepEqual(lockProblems(miss.dir, miss.lock), ["missing file a"]);
  const extra = make({ a: "A", b: "x" });
  assert.deepEqual(lockProblems(extra.dir, extra.lock), ["file not in the lock: b"]);
  const other = make({ a: "A" }, "v-other");
  assert.ok(lockProblems(other.dir, other.lock).some((p) => p.startsWith("version v-other")));
});
