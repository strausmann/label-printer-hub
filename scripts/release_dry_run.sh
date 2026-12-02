#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

# Compute the version semantic-release would release for a commit message, without
# publishing anything. Everything happens in a throw-away git repository with a local
# bare repository as its "remote"; no network, no token, no tag leaves the temp dir.
#
# Usage:
#   scripts/release_dry_run.sh "<commit message>"   print the next version, or "none"
#   scripts/release_dry_run.sh --notes "<message>" [--highlights <file>]
#                                                   print the generated release notes
#   scripts/release_dry_run.sh --changelog "<message>" [--highlights <file>]
#                                                   run a real release in the throw-away
#                                                   repository (analyzer, notes and changelog
#                                                   plugins only) and print its CHANGELOG.md
#   scripts/release_dry_run.sh --all                run every sample message of
#                                                   scripts/test_release_impact.py and compare
#                                                   with release_impact.py (exit 1 on a difference)
#
# --highlights copies <file> to release-notes/<next version>.md in the throw-away repository,
# so the notes plugin (.github/release-tools/highlights-notes.mjs, #408) prints it under the
# version heading. The --changelog run publishes only into the local bare repository: no github,
# git or exec plugin is loaded, the remote is a file:// path and every token is unset.
#
# Needs: `npm ci --ignore-scripts` in .github/release-tools, python3, git.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SR="$ROOT/.github/release-tools/node_modules/.bin/semantic-release"

if [[ ! -x "$SR" ]]; then
  echo "semantic-release not installed: run 'npm ci --ignore-scripts' in .github/release-tools" >&2
  exit 2
fi

# The temp dir goes away on every exit path, including errors and signals.
TMP_DIR=""
trap '[[ -z "$TMP_DIR" ]] || rm -rf "$TMP_DIR"' EXIT
trap 'exit 130' INT TERM

# Run one dry run. $1 = mode (version|notes|changelog), $2 = commit message,
# $3 = optional highlights file.
dry_run() {
  local mode="$1" message="$2" highlights="${3:-}" tmp next=""
  if [[ -n "$highlights" ]]; then
    [[ -f "$highlights" ]] || { echo "highlights file not found: $highlights" >&2; return 2; }
    highlights="$(cd "$(dirname "$highlights")" && pwd)/$(basename "$highlights")"
    # The version the sample message releases from v1.0.0, computed the way the guard does.
    next="$(python3 - "$ROOT" "$message" <<'PY'
import sys
sys.path.insert(0, sys.argv[1] + "/scripts")
import release_impact as ri
impact = ri.commit_impact(ri.parse_commit(sys.argv[2], "0" * 40), ri.load_release_rules())
print(ri.bump("1.0.0", impact) or "")
PY
)"
    [[ -n "$next" ]] || { echo "the message releases nothing, no place for highlights" >&2; return 2; }
  fi
  tmp="$(mktemp -d)"
  TMP_DIR="$tmp"
  # Never inherit CI or token variables: this must not be able to publish.
  local -a clean_env=(env -u GITHUB_TOKEN -u GH_TOKEN -u NPM_TOKEN -u GITHUB_REPOSITORY -u GITHUB_ACTIONS -u CI
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null)
  (
    set -euo pipefail
    cd "$tmp"
    git init -q --bare -b main remote.git
    git init -q -b main work
    cd work
    git config user.name "Dry Run"
    git config user.email "dry-run@example.invalid"
    git config commit.gpgsign false
    git remote add origin "file://$tmp/remote.git"
    git commit -q --allow-empty -m "chore: initial"
    git tag v1.0.0
    printf '%s\n' "$message" | git commit -q --allow-empty --allow-empty-message --cleanup=verbatim -F -
    git push -q origin main
    if [[ "$mode" != "version" ]]; then
      # The notes plugin runs `python3 scripts/release_impact.py highlights` in its working
      # directory, this repository. Neither file is committed: semantic-release only reads them.
      mkdir -p scripts release-notes
      cp "$ROOT/scripts/release_impact.py" scripts/
      if [[ -n "$highlights" ]]; then
        cp "$highlights" "release-notes/$next.md"
      fi
    fi
    python3 - "$ROOT" "$tmp/remote.git" "$mode" > .releaserc.json <<'PY'
import json, sys
root, remote, mode = sys.argv[1:4]
with open(root + "/.releaserc.json", encoding="utf-8") as fh:
    cfg = json.load(fh)
notes_plugin = "./.github/release-tools/highlights-notes.mjs"
keep = ["@semantic-release/commit-analyzer"]
if mode in ("notes", "changelog"):
    keep.append(notes_plugin)
if mode == "changelog":
    keep.append("@semantic-release/changelog")
plugins = []
for plugin in cfg["plugins"]:
    entry = plugin if isinstance(plugin, list) else [plugin, {}]
    if entry[0] not in keep:
        continue
    if entry[0] == notes_plugin:
        # semantic-release resolves a relative plugin path against its working directory,
        # this throw-away repository. The plugin stays where it is, so its import of the
        # generator still resolves from .github/release-tools/node_modules.
        entry = [root + "/.github/release-tools/highlights-notes.mjs", *entry[1:]]
    plugins.append(entry)
cfg["plugins"] = plugins
cfg["repositoryUrl"] = "file://" + remote
cfg["branches"] = ["main"]
json.dump(cfg, sys.stdout, indent=2)
PY
    if [[ "$mode" == "changelog" ]]; then
      "${clean_env[@]}" "$SR" --no-ci 2>&1
    else
      "${clean_env[@]}" "$SR" --dry-run --no-ci 2>&1
    fi
  ) > "$tmp/out.log" || { cat "$tmp/out.log" >&2; return 1; }
  if [[ "$mode" == "notes" ]]; then
    sed -n '/Release note for version/,$p' "$tmp/out.log"
  elif [[ "$mode" == "changelog" ]]; then
    if [[ ! -f "$tmp/work/CHANGELOG.md" ]]; then
      cat "$tmp/out.log" >&2
      echo "no CHANGELOG.md was written" >&2
      return 1
    fi
    cat "$tmp/work/CHANGELOG.md"
  elif grep -q 'The next release version is' "$tmp/out.log"; then
    sed -n 's/.*The next release version is \([0-9][0-9.]*\).*/\1/p' "$tmp/out.log" | head -1
  else
    echo none
  fi
}

usage() {
  echo "usage: $0 \"<commit message>\" | --notes|--changelog \"<message>\" [--highlights <file>] | --all" >&2
  exit 2
}

if [[ $# -eq 0 ]]; then
  usage
fi

# --notes and --changelog: $1 mode flag, $2 message, then optionally --highlights <file>.
with_highlights() {
  local mode="$1" message="${2:-}"
  [[ -n "$message" ]] || usage
  shift 2
  case "$#:${1:-}" in
    0:) dry_run "$mode" "$message" ;;
    2:--highlights) dry_run "$mode" "$message" "$2" ;;
    *) usage ;;
  esac
}

case "$1" in
  --notes) with_highlights notes "${@:2}" ;;
  --changelog) with_highlights changelog "${@:2}" ;;
  --all)
    exec python3 - "$ROOT" <<'PY'
import subprocess, sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "scripts"))
import release_impact as ri
import test_release_impact as t

rules = ri.load_release_rules()
diffs, ran = [], 0
for message in t.sample_messages():
    impact = ri.commit_impact(ri.parse_commit(message, "0123456789abcdef"), rules)
    expected = ri.bump("1.0.0", impact) or "none"
    got = subprocess.run(
        [str(root / "scripts" / "release_dry_run.sh"), message],
        check=True, stdout=subprocess.PIPE, text=True,
    ).stdout.strip()
    ran += 1
    if got != expected:
        diffs.append((message, expected, got))
print(f"ran {ran} sample messages, {len(diffs)} differences")
for message, expected, got in diffs:
    print(f"DIFF {message!r}: release_impact says {expected}, semantic-release says {got}")
sys.exit(1 if diffs else 0)
PY
    ;;
  *) dry_run version "$1" ;;
esac
