// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-5 — Overview: Recent jobs with a time on each row (#470).

import { badge, icon, shell } from "../lib.mjs";

// "Now" in this mockup is Sat 12 Dec 2026, 14:40. Rules in README; full time stays in title / datetime.
const JOBS = [
  ["Spool label #41", "Tape printer 1", "Just now", "2026-12-12T14:39:48", "Sat 12 Dec 2026, 14:39:48", ["Printing", "info", "clock"]],
  ["Grocy: wheat flour", "Tape printer 1", "5 min ago", "2026-12-12T14:35:12", "Sat 12 Dec 2026, 14:35:12", ["Done", "ok", "check"]],
  ["Sheet 4 of 6", "Office page printer", "2 h ago", "2026-12-12T12:41:03", "Sat 12 Dec 2026, 12:41:03", ["Failed", "bad", "x"]],
  ["Asset tag AT-0042", "Tape printer 2", "Yesterday 14:02", "2026-12-11T14:02:30", "Fri 11 Dec 2026, 14:02:30", ["Done", "ok", "check"]],
  ["Shelf label ×3", "Tape printer 1", "8 Dec, 17:05", "2026-12-08T17:05:44", "Tue 8 Dec 2026, 17:05:44", ["Done", "ok", "check"]],
  ["Spool label #38", "Tape printer 1", "28 Nov, 09:15", "2026-11-28T09:15:09", "Sat 28 Nov 2026, 09:15:09", ["Done", "ok", "check"]],
  ["Asset tag AT-0007", "Tape printer 2", "30 Dec 2025, 16:20", "2025-12-30T16:20:51", "Tue 30 Dec 2025, 16:20:51", ["Done", "ok", "check"]],
];

const row = ([title, printer, rel, iso, full, [bl, bk, bi]], i) => `<li class="panel jrow"><span class="col g4" style="gap:0"><a href="#" class="bold" style="color:var(--link)">${title}</a>
  <span class="small muted">${printer} · <span class="t2"><time datetime="${iso}" title="${full}">${rel}</time>${i === 3 ? `<span class="tip" role="tooltip" data-only="hover">${full}</span>` : ""}</span></span></span>${badge(bl, bk, bi)}</li>`;

const block = (h, inner) => `<section class="panel col g12"><h2 class="section">${h}</h2>${inner}</section>`;

export default {
  file: "p2-05-recent-jobs-time",
  title: "P2-5 Overview: Recent jobs with time",
  views: ["default", "hover"],
  viewSpecs: [{ id: "default" }, { id: "hover" }],
  body: () =>
    shell({
      active: "Overview",
      tab: "Overview",
      content: `<div class="col g24"><h1 class="title">Overview</h1>
      <div class="block-grid">${block("Printing now", `<p><a href="#" class="bold" style="color:var(--link)">Spool label #41</a><br><span class="small muted">Tape printer 1</span></p>`)}
        ${block("Needs attention", `<p><a href="#" class="bold" style="color:var(--link)">Sheet 4 of 6</a><br><span class="small muted">Office page printer · The page did not print</span></p>`)}
        ${block("Material", `<p class="small"><span class="bold">Tape printer 2</span> reports material low</p>`)}</div>
      <section class="col g12" aria-labelledby="recent-h"><h2 class="section" id="recent-h">Recent jobs</h2><ul class="col g8">${JOBS.map(row).join("")}</ul></section></div>`,
      notes: [
        "Each recent job now shows when it was made, next to the printer, the way the Jobs list does. Same helper on both pages, so they always agree (#470). Now is Sat 12 Dec 2026, 14:40 in this mockup.",
        "<strong>Rules.</strong> Under a minute: Just now. Under an hour: N min ago. Today: N h ago. Yesterday: Yesterday 14:02. This year: 8 Dec, 17:05. An earlier year adds it: 30 Dec 2025, 16:20. German view: <em>vor 5 Min.</em>, <em>Gestern 14:02</em>, <em>8.12. 17:05</em>, <em>30.12.2025 16:20</em>. The full time sits in <code>title</code> and <code>datetime</code> of the <code>&lt;time&gt;</code> element.",
        "View <code>hover</code> draws what a pointer sees on the Yesterday row (the app uses the browser's own tooltip). A phone has no hover: the full time is on the job's page.",
      ],
    }),
};
