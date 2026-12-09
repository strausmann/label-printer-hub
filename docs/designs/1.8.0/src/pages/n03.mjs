// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// N3 — Settings › Access and keys: limit a key to printers (newcomer walkthrough, item 6).

import { badge, btn, checkbox, field, input, seg, shell } from "../lib.mjs";

const PRINTERS = [["Kitchen QL", "QL-1110NWB", true], ["Workshop PT", "PT-P750W", false], ["Office laser", "Page printer", false]];
const list = (enabled) => `<ul class="col printers${enabled ? "" : " off"}" aria-label="Printers">${PRINTERS.map(([n, m, on]) => `<li class="row between g8"><span>${checkbox(n, enabled && on)}</span><span class="small faint">${m}</span></li>`).join("")}</ul>`;

const form = (admin) => `<section class="panel col g16" aria-label="New key">
  ${field("Key name", input("grocy-labels"), "A name that tells you who uses it, for example “Kept”.")}
  <div class="field"><label>Scopes</label><div class="row g16 wrap-row">${checkbox("read", true)}${checkbox("print", true)}${checkbox("admin", admin)}</div></div>
  <div class="field"><label>Printers</label>${admin ? `<div class="off-seg" aria-disabled="true">${seg(["All printers", "Only these printers"], "All printers")}</div>` : seg(["All printers", "Only these printers"], "Only these printers")}
    ${admin ? `<p class="hint">An admin key always acts on every printer.</p>` : `${list(true)}<p class="hint">The key can print only on the printers you tick. Grocy's label key should be limited to the printer of its labels.</p>`}</div>
  <div>${btn("Create key", "primary")}</div></section>`;

const rows = `<ul class="col g8" aria-label="Keys">
  <li class="item-card"><div class="row between wrap-row g8"><span class="bold">grocy-labels</span><span class="row g8">${badge("print")}${btn("Printers", "sm")}${btn("Revoke", "sm")}</span></div>
    <span class="small muted"><span class="mono">lh_pat_9fK2…</span> · Only Kitchen QL · Never used</span></li>
  <li class="item-card"><div class="row between wrap-row g8"><span class="bold">first-admin</span><span class="row g8">${badge("admin")}${btn("Revoke", "sm")}</span></div>
    <span class="small muted"><span class="mono">lh_pat_eqa1…</span> · All printers · Last used today</span></li></ul>`;

const editRow = `<li class="item-card on col g16"><div class="row between wrap-row g8"><span class="bold">grocy-labels</span>${badge("print")}</div>
  <div class="field"><label>Printers</label>${seg(["All printers", "Only these printers"], "Only these printers")}${list(true)}</div>
  <div class="row g8 wrap-row">${btn("Save printers", "primary")}${btn("Cancel")}</div></li>`;

export default {
  dir: "newcomer",
  file: "n03-key-printers",
  title: "N3 Key limited to printers",
  views: ["default", "admin", "edit"],
  viewSpecs: [{ id: "default", kb: true }, { id: "admin" }, { id: "edit" }],
  css: `.printers{list-style:none;margin:8px 0 0;padding:4px 12px;border-radius:var(--r-2);background:var(--sunken)}
.printers li{min-height:44px}
.off-seg{opacity:.55}`,
  body: () => shell({
    active: "Settings", tab: null,
    content: `<div class="col g24"><h1 class="title">Settings</h1>
      <div class="tabs" role="tablist"><span class="t">General</span><span class="t">Printers</span><span class="t">Integrations</span><span class="t on">Access and keys</span><span class="t">Jobs</span><span class="t">System</span></div>
      <div class="col g16" style="max-width:40rem"><div class="col g4"><h2 class="section">API keys</h2><p class="muted">A key opens the API and the browser sign-in. read looks, print also prints, admin also changes settings.</p></div>
      <div data-only="default">${form(false)}</div><div data-only="admin">${form(true)}</div>
      <div data-not="edit">${rows}</div>
      <ul class="col g8" data-only="edit">${editRow}<li class="item-card"><div class="row between wrap-row g8"><span class="bold">first-admin</span>${badge("admin")}</div><span class="small muted">All printers · Last used today</span></li></ul></div></div>`,
    notes: [
      "Item 6 of the newcomer walkthrough: the Grocy panel and the docs say to limit the label key to its printer, but the form had no field for it. The API already takes <code>allowed_printer_ids</code> on create and on <code>PATCH</code> (#283).",
      "View <code>default</code>: a print key; <b>Printers</b> is a two-way choice, and the list of printers opens with \"Only these printers\". Creating with \"Only these\" and nothing ticked is refused in the form.",
      "View <code>admin</code>: with the admin scope ticked the choice is fixed on \"All printers\" and greyed out; the hub refuses a printer list on an admin key (422 <code>admin_key_not_restrictable</code>).",
      "View <code>edit</code>: <b>Printers</b> on a key row opens the same choice in place and saves it with <code>PATCH</code>; the key itself is not shown again. Each row says \"All printers\" or \"Only …\".",
    ],
  }),
};
