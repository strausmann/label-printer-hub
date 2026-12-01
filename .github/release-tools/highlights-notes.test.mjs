// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Tests of the release-notes plugin (#408). Run with:
//   (cd .github/release-tools && npm ci --ignore-scripts) && node --test '.github/release-tools/*.test.mjs'
//
// generateNotes runs the real notes generator on a fake commit and the real `python3
// scripts/release_impact.py highlights` call, against a stub script in a temporary working
// directory, so the argv, the working directory and the exit code are exercised as in a release.

import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { generateNotes, insertHighlights } from "./highlights-notes.mjs";

const GENERATED = [
  "## [1.1.0](https://github.com/o/r/compare/v1.0.0...v1.1.0) (2026-12-01)",
  "",
  "### Features",
  "",
  "* add a thing ([0123456](https://github.com/o/r/commit/0123456))",
  "",
  "",
].join("\n");

const HIGHLIGHTS = "Summary of the release.\n\n### Highlights\n\n- **A.** B. (#1)\n\n";

test("inserts the highlights between the version heading and ### Features", () => {
  const out = insertHighlights(GENERATED, HIGHLIGHTS);
  const lines = out.split("\n");
  assert.match(lines[0], /^## \[1\.1\.0\]/);
  assert.equal(lines[1], "");
  assert.equal(lines[2], "Summary of the release.");
  const highlights = lines.indexOf("### Highlights");
  const features = lines.indexOf("### Features");
  assert.ok(highlights > 0 && highlights < features, out);
  // exactly one blank line between the highlights and the generated sections
  assert.equal(lines[features - 1], "");
  assert.notEqual(lines[features - 2], "");
  assert.ok(out.endsWith(GENERATED.slice(GENERATED.indexOf("### Features"))), out);
});

test("inserts under a heading without brackets and without a blank line after it", () => {
  const out = insertHighlights("## 1.1.0 (2026-12-01)\n### Features\n\n* x\n", "Text.\n");
  assert.equal(out, "## 1.1.0 (2026-12-01)\n\nText.\n\n### Features\n\n* x\n");
});

test("keeps the notes unchanged without highlights", () => {
  assert.equal(insertHighlights(GENERATED, ""), GENERATED);
  assert.equal(insertHighlights(GENERATED, "\n\n"), GENERATED);
});

test("throws without a version heading", () => {
  assert.throws(() => insertHighlights("### Features\n\n* x\n", HIGHLIGHTS), {
    message: "highlights: version heading not found",
  });
});

// ------------------------------------------------------------------ generateNotes end to end

const dirs = [];
after(async () => Promise.all(dirs.map((dir) => rm(dir, { recursive: true, force: true }))));

/** A working directory whose scripts/release_impact.py behaves as `body` says. */
async function workdir(body) {
  const dir = await mkdtemp(join(tmpdir(), "highlights-notes-"));
  dirs.push(dir);
  await mkdir(join(dir, "scripts"));
  await writeFile(join(dir, "scripts", "release_impact.py"), body);
  return dir;
}

function context(cwd) {
  const logger = { log() {}, warn() {}, error() {}, success() {} };
  return {
    cwd,
    env: {},
    logger,
    options: { repositoryUrl: "https://github.com/o/r.git" },
    lastRelease: { gitTag: "v1.0.0", gitHead: "a".repeat(40), version: "1.0.0" },
    nextRelease: { gitTag: "v1.1.0", gitHead: "b".repeat(40), version: "1.1.0" },
    commits: [
      {
        hash: "0123456789abcdef0123456789abcdef01234567",
        message: "feat(ui): add a thing",
        commit: { short: "0123456" },
      },
    ],
  };
}

const CONFIG = { preset: "conventionalcommits" };

// The stub records its argv so the test sees exactly what the plugin ran.
const STUB = (output, code) => `import json, pathlib, sys
pathlib.Path(__file__).with_name("argv.json").write_text(json.dumps(sys.argv[1:]))
sys.stdout.write(${JSON.stringify(output)})
sys.exit(${code})
`;

test("generateNotes puts the highlights under the generated version heading", async () => {
  const cwd = await workdir(STUB(HIGHLIGHTS, 0));
  const notes = await generateNotes(CONFIG, context(cwd));
  const lines = notes.split("\n");
  const heading = lines.findIndex((line) => /^#{1,3} \[?1\.1\.0/.test(line));
  assert.equal(heading, 0, notes);
  assert.equal(lines.slice(heading + 1).find((line) => line.trim()), "Summary of the release.");
  assert.ok(lines.indexOf("### Highlights") < lines.indexOf("### Features"), notes);
  const { readFile } = await import("node:fs/promises");
  const argv = JSON.parse(await readFile(join(cwd, "scripts", "argv.json"), "utf8"));
  assert.deepEqual(argv, ["highlights", "--next", "1.1.0"]);
});

test("generateNotes keeps the generator's notes without a highlights file", async () => {
  const plain = await generateNotes(CONFIG, context(await workdir(STUB("", 0))));
  assert.match(plain, /^## \[1\.1\.0\]/);
  assert.ok(!plain.includes("Highlights"), plain);
  assert.ok(plain.includes("### Features"), plain);
});

test("throws when the highlights command exits non-zero", async () => {
  const cwd = await workdir(STUB("", 1));
  await assert.rejects(generateNotes(CONFIG, context(cwd)));
});
