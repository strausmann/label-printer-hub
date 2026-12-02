// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// N2 — The empty overview of a fresh install points to the first steps (newcomer walkthrough, item 7).

import { btn, icon, shell } from "../lib.mjs";

const tiles = `<div class="grid3">
  <section class="panel col g8"><h2 class="section">Printing now</h2><p class="muted">Nothing is printing.</p></section>
  <section class="panel col g8"><h2 class="section">Needs attention</h2><p class="muted">Nothing needs attention.</p></section>
  <section class="panel col g8"><h2 class="section">Material</h2><p class="muted">No printers yet.</p></section></div>`;

const step = (title, text, action) => `<li class="step"><div class="col g4"><span class="bold">${title}</span><span class="muted">${text}</span></div>${action}</li>`;

const setup = `<section class="panel col g16 setup" aria-labelledby="setup-heading" data-not="read">
  <div class="col g4"><h2 id="setup-heading" class="section">Set up this hub</h2>
  <p class="muted">The hub has no printer yet. These steps take a few minutes; the panel goes away once a printer is added.</p></div>
  <ol class="col g8">
    ${step("Add a printer", "A tape printer (P-touch or QL) by its address, or a page printer for sheets of labels.", btn("Add a printer", "primary", "plus"))}
    ${step("Connect an app", "Optional: Snipe-IT, Grocy or Spoolman, so a scan finds the item and its label.", btn("Open Settings › Integrations"))}
    ${step("Print a test label", "On the printer's page, press Test print. The hub checks the printer first.", `<span class="small faint">After the first step</span>`)}
  </ol>
  <a class="small" href="#">Getting started on labelyard.app ${icon("external", 14)}</a>
</section>
<section class="col g8" data-only="read"><h2 class="section">Printers</h2><p class="muted">No printers yet. An admin adds them under Settings › Printers.</p></section>`;

export default {
  dir: "newcomer",
  file: "n02-empty-overview",
  title: "N2 Empty overview: first steps",
  views: ["default", "read"],
  viewSpecs: [{ id: "default" }, { id: "read" }],
  css: `.setup ol{list-style:none;margin:0;padding:0}
.step{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;padding:12px;border-radius:var(--r-2);background:var(--sunken)}
.step .col{flex:1 1 18rem;min-width:0}`,
  body: () => shell({
    active: "Overview", tab: "Overview",
    content: `<div class="col g24"><h1 class="title">Overview</h1>${tiles}${setup}
      <section class="col g8"><h2 class="section">Recent jobs</h2><p class="muted">No jobs yet.</p></section></div>`,
    notes: [
      "Item 7 of the newcomer walkthrough: after the first sign-in the overview said only \"No printers yet.\" and gave no next step.",
      "View <code>default</code> (admin key, no printer): the Printers section becomes \"Set up this hub\" with three steps. Only the first has the primary button; the second is optional and links to the integrations; the third has no button until a printer exists. The panel is gone as soon as one printer exists, so it never competes with a working overview.",
      "The steps are a real ordered list without numbers, so a screen reader announces the order.",
      "View <code>read</code>: a key below admin cannot add printers, so it gets the plain line with who adds them.",
    ],
  }),
};
