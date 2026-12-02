// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// semantic-release plugin: the release notes generator plus the maintainer-written highlights
// (#408, ADR 0025 amendment). It takes the place of @semantic-release/release-notes-generator in
// .releaserc.json and passes the generator's options through unchanged.
//
// Why a wrapper and not a second plugin: semantic-release concatenates the notes of every plugin
// in plugin order, so a plugin before the generator would print the highlights ABOVE the
// `## [x.y.z]` heading, and in CHANGELOG.md they would land under the previous release. This
// plugin inserts them right after the version heading, above `### Features`. The changelog,
// github and git plugins all use the same nextRelease.notes, so the position is the same in the
// GitHub release and in CHANGELOG.md.
//
// The highlights come from `python3 scripts/release_impact.py highlights --next <version>`: it
// validates release-notes/<version>.md against release-notes/TEMPLATE.md and prints it without
// its comments, prints nothing when there is no file, and exits non-zero on a violation, which
// stops the release here. The command is fixed and runs without a shell; the version comes from
// semantic-release and is validated again by the script.

import { execFile } from "node:child_process";
import { promisify } from "node:util";

import { generateNotes as generateReleaseNotes } from "@semantic-release/release-notes-generator";

const run = promisify(execFile);

// The generator's version heading: `## [1.8.0](compare-url) (date)`, or `## 1.8.0 (date)` when
// it cannot build a compare URL; `#` for a major in some presets, `###` for a patch.
const VERSION_HEADING = /^#{1,3} \[?\d+\.\d+\.\d+/;

/**
 * The notes with `highlights` after the version heading and its blank line, separated by one
 * blank line from what follows. Empty highlights return the notes unchanged.
 */
export function insertHighlights(notes, highlights) {
  const text = highlights.trim();
  if (!text) {
    return notes;
  }
  const lines = notes.split("\n");
  const heading = lines.findIndex((line) => VERSION_HEADING.test(line));
  if (heading === -1) {
    throw new Error("highlights: version heading not found");
  }
  let rest = heading + 1;
  while (rest < lines.length && lines[rest].trim() === "") {
    rest += 1;
  }
  return [...lines.slice(0, heading + 1), "", text, "", ...lines.slice(rest)].join("\n");
}

export async function generateNotes(pluginConfig, context) {
  const notes = await generateReleaseNotes(pluginConfig, context);
  const version = context.nextRelease.version;
  let highlights;
  try {
    ({ stdout: highlights } = await run(
      "python3",
      ["scripts/release_impact.py", "highlights", "--next", version],
      { cwd: context.cwd, encoding: "utf8", maxBuffer: 1024 * 1024 },
    ));
  } catch (error) {
    throw new Error(
      `highlights: release-notes/${version}.md was refused, the release stops:\n${error.stderr || error.message}`,
    );
  }
  if (!highlights.trim()) {
    context.logger?.log(`No release-notes/${version}.md; the notes are the generated ones.`);
    return notes;
  }
  context.logger?.log(`Inserted release-notes/${version}.md under the version heading.`);
  return insertHighlights(notes, highlights);
}
