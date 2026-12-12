// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-3 — Grocy page: tabs Connection and Labels (the Grocy label settings, moved without change).

import { badge, btn, field, icon, note, select } from "../lib.mjs";
import { actionBar, connectionPanel, crumbs, pageHead, sealed, settingsFrame, tabBar } from "../parts.mjs";

const connection = `<div role="status">${note("ok", "Connected", "Grocy answered. Last checked 2 min ago.")}</div>
  <section class="panel col g16" aria-label="Connection">${connectionPanel("grocy", { kb: "url", secret: sealed("API key") })}${actionBar()}</section>`;

const TYPES = [["Product", "Name with code"], ["Stock entry", "Name, code and detail line"], ["Chore", "Name with code"], ["Battery", "Name with code"], ["Recipe", "Name with code"]];
const row = ([t, l]) => `<li class="grid2" style="grid-template-columns:8rem minmax(0,1fr) minmax(0,1fr);align-items:start;background:var(--sunken);border-radius:var(--r-2);padding:12px"><span class="bold row" style="min-height:44px;align-self:end">${t}</span>${field("Layout", select(l))}${field("Printer", select("Same as default"))}</li>`;

const labels = `<section class="panel col g24" aria-label="Labels">
  <div class="col g4"><div class="row between wrap-row g8"><h3 class="section">Grocy labels</h3>${badge("On", "ok", "check")}</div>
  <p class="muted">Grocy can send its own labels to this hub: products, stock entries, chores, batteries and recipes. Each label becomes a print job on the printer you choose here. On a page printer it takes one cell of a sheet: the next free cell of the fullest started sheet of its sheet type, else a new sheet.</p></div>
  <div class="col g16">${field("Print Grocy's labels", `<div class="row g8"><span class="check"><span class="box on">${icon("check", 14)}</span><span>On</span></span></div>`, "While this is off, the hub refuses labels from Grocy.")}
    <div class="narrow-none">${field("Default printer", select("Tape printer 1 (P-touch)"))}</div></div>
  <div class="col g12"><h4 class="bold">Per label type</h4><ul class="col g12 gl">${TYPES.map(row).join("")}</ul>
    <p class="hint">The layout with a detail line needs a second line from Grocy. Grocy sends one only for a stock entry with a due date; other labels print without the detail line.</p></div>
  <div class="row g8 wrap-row">${btn("Save", "primary")}</div>
  <div class="col g12"><h4 class="bold">In Grocy's config.php</h4>
    <p>Add these lines to Grocy's <code>data/config.php</code> and replace <code>&lt;print-key&gt;</code> with an API key of this hub.</p>
    <pre class="cfg" tabindex="0" role="region" aria-label="Lines for Grocy's config.php"><code>Setting('FEATURE_FLAG_LABEL_PRINTER', true);
Setting('LABEL_PRINTER_WEBHOOK', 'https://labels.example.invalid/api/v1/webhook/grocy/label?token=&lt;print-key&gt;');
Setting('LABEL_PRINTER_RUN_SERVER', true);
Setting('LABEL_PRINTER_HOOK_JSON', true);</code></pre>
    <div>${btn("Copy lines")}</div>
    <div class="note info" style="flex-direction:column">${badge("About the key", "warn", "warn")}<span>Use a key with the print scope, restricted to the label printer. Grocy writes the address with the key to its own log, and shows it to the Grocy user when the hub refuses a label or does not answer within 2 seconds.</span><span>Create the key under <a href="#">Access and keys</a>.</span></div></div>
</section>`;

const V = { connection: { tab: "Connection", inner: connection }, labels: { tab: "Labels", inner: labels } };

export default {
  file: "p2-03-grocy",
  title: "P2-3 Settings: Grocy",
  views: Object.keys(V),
  viewSpecs: [{ id: "connection", kb: true }, { id: "labels" }],
  css: `.note.info .badge{align-self:flex-start}.cfg{margin:0;max-width:100%;overflow-x:auto;border-radius:var(--r-2);background:var(--sunken);padding:12px;font-size:13px}.cfg code{font-family:"Atkinson Hyperlegible Mono",monospace}
  @media(max-width:639px){.gl .grid2{grid-template-columns:minmax(0,1fr)!important}.gl .row.bold{min-height:0!important}}`,
  body: () =>
    settingsFrame(
      Object.entries(V)
        .map(([id, v]) => `<div data-only="${id}" class="col g16">${crumbs("grocy", v.tab)}${pageHead("grocy", "ok")}${tabBar("grocy", v.tab)}${v.inner}</div>`)
        .join(""),
      {
        notes: [
          "Two tabs, both with content today: Connection (address, public web address, API key, timeout, test) and Labels (the Grocy label settings, unchanged: switch, default printer, layout and printer per label type, and the config.php lines for Grocy).",
          "Route per tab: <code>/settings/integrations/grocy/connection</code> and <code>/settings/integrations/grocy/labels</code>. \"Open Grocy page\" goes to <code>/integrations/grocy</code>; that page links back to these settings (#388).",
          "The API key is sealed (Replace / Clear, never shown). Phone: the layout and printer selects of each label type stack under the type name.",
        ],
      },
    ),
};
