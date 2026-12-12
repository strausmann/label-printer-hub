// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-6 — Item list on an integration's work page: a link out to the item in the source app (rest of #243).

import { badge, btn, icon, select, shell } from "../lib.mjs";

const APP = {
  grocy: {
    name: "Grocy", heading: "All items", filter: "Filter the items", hint: "Every word must match.", total: 128, host: "grocy.example.invalid",
    rows: [[1, "Wheat flour type 550", "2 kg · Pantry"], [2, "Oat milk", "6 packs · Cellar"], [3, "Basmati rice", "4 kg · Pantry"], [4, "Rapeseed oil", "3 bottles · Pantry"], [5, "Dishwasher tabs", "1 box · Utility room"], [6, "Rolled oats, organic, large pack from the wholesale shop", "2 bags · Pantry"], [7, "Coffee beans", "2 kg · Kitchen"], [8, "Tea, black, loose", "500 g · Kitchen"]],
  },
  spoolman: {
    name: "Spoolman", heading: "All spools", filter: "Filter the spools", hint: "Every word must match: vendor, filament, material, location or lot. A number is a spool ID, 41-50 a range of IDs.", total: 64, host: "spoolman.example.invalid",
    rows: [[41, "Basalt Gray PLA", "Example Filaments · PLA · 812 g left · Shelf A", "#6B6F73"], [42, "Signal Red PETG", "Example Filaments · PETG · 640 g left · Shelf A", "#C23B2E"], [43, "Matte Forest Green PLA+ Silk Dual Colour Extra Long Product Name", "Sample Polymers · PLA · 120 g left · Dry box 2", "#2F6B45"], [44, "Natural ABS", "Sample Polymers · ABS · 990 g left · Shelf B", "#E9E2D0"], [45, "Ocean Blue TPU", "Example Filaments · TPU · 300 g left · Shelf B", "#2F55A4"], [46, "Black PLA", "Example Filaments · PLA · 45 g left · Shelf A", "#1F1D1A"]],
  },
};

function page(key, { link }) {
  const a = APP[key];
  const rows = a.rows.map(([id, name, facts, color]) => `<li class="irow"><span class="cb"><span class="box"></span></span>
    ${color ? `<span class="sw" style="background:${color}" aria-hidden="true"></span>` : `<span class="sw" style="background:var(--sunken)" aria-hidden="true"></span>`}
    <code class="id">#${id}</code><span class="info"><a href="#" class="nm">${name}</a><span class="facts">${facts}</span></span>
    ${link ? `<a class="ext" href="#" target="_blank" rel="noopener noreferrer" title="Open in ${a.name}" aria-label="Open ${name} in ${a.name} (opens in a new tab)">${icon("external", 20)}</a>` : ""}</li>`).join("");
  const hint = link
    ? `<p class="row g8 small muted"><span style="color:var(--link)">${icon("external", 16)}</span>Opens the item in ${a.name} in a new tab.</p>`
    : `<p class="row g8 small muted" data-admin>${icon("info", 16)}<span>No public web address is set for ${a.name}, so the rows have no link to it. Set one under <a href="#">Settings › Integrations › ${a.name}</a>.</span></p>`;
  return `<div class="col g24">
    <div class="col g8"><p class="small faint">Integrations <span aria-hidden="true">›</span> ${a.name}</p>
      <header class="row wrap-row g12"><h1 class="title">${a.name}</h1>${badge("Configured", "ok", "check")}
        <a class="btn" href="#" target="_blank" rel="noopener noreferrer">Open ${a.name}&nbsp;↗</a>${btn("Settings", "", "settings")}</header></div>
    <section class="panel col g16" aria-labelledby="all-h">
      <div class="row between wrap-row g8"><h2 class="section" id="all-h">${a.heading}</h2><span class="small muted tnum">${a.total} in all</span></div>
      <div class="col g8"><div class="input" data-kbfocus>${icon("search", 18)}<span class="grow faint">${a.filter}</span></div><p class="hint">${a.hint}</p></div>
      <div class="col g4"><span class="lbl">Printer</span>${select("Tape printer 1 (P-touch), 12 mm tape")}</div>
      <div class="row wrap-row g16"><span class="check"><span class="box"></span><span>Select all shown (${a.rows.length})</span></span><span class="grow"></span>
        <div class="row g8"><span class="lbl">Layout</span><div style="min-width:12rem">${select("Name with code")}</div></div>
        <div class="row g8"><span class="lbl">Copies</span><div class="input" style="width:5rem"><span class="mono">1</span></div></div>
        ${btn("Add to cart", "primary disabled")}</div>
      <div class="lsplit">
        <div class="col g8" style="order:1">${hint}<ul aria-label="${a.heading}">${rows}</ul><div>${btn("Show more")}</div></div>
        <aside class="col g8 only-wide" style="border:1px solid var(--line);border-radius:var(--r-3);padding:12px;order:2"><h3 class="bold">Preview</h3>
          <div style="border:1px solid var(--line-strong);border-radius:var(--r-1);padding:10px;background:#fff;color:#1B1B1B;font-weight:700">${a.rows[0][1]}<br><span class="mono" style="font-weight:600">#${a.rows[0][0]}</span></div>
          <p class="small muted">For Tape printer 1, 12 mm tape.</p></aside></div>
    </section></div>`;
}

export default {
  file: "p2-06-item-list-links",
  title: "P2-6 Item list: Open in the source app",
  views: ["default", "no-address", "spools"],
  css: `.lsplit{display:grid;gap:16px;grid-template-columns:minmax(0,1fr) 16rem;align-items:start}@media(max-width:1023px){.lsplit{grid-template-columns:minmax(0,1fr)}}`,
  viewSpecs: [{ id: "default", kb: true }, { id: "no-address", kb: true }, { id: "spools", kb: true }],
  body: () =>
    shell({
      active: "Grocy",
      tab: "",
      content: `<div data-only="default">${page("grocy", { link: true })}</div><div data-only="no-address">${page("grocy", { link: false })}</div><div data-only="spools">${page("spoolman", { link: true })}</div>`,
      notes: [
        "Each row gets an external-link button at its end: opens the item in the source app, in a new tab (<code>target=\"_blank\" rel=\"noopener noreferrer\"</code>). Icon only, 44 px wide, with a tooltip and the accessible name \"Open Wheat flour type 550 in Grocy (opens in a new tab)\"; the line above the list explains the icon once. The row's name still opens the item in the hub.",
        "The link is built from the integration's public web address (settings, P2-2 and P2-3). Without one, no row shows a link. In view <code>no-address</code> an admin is told why and where to set it; a key below admin sees no hint.",
        "The page also links to the integration's settings (admin only), the counterpart to \"Open Grocy page\" on the settings page (#388). View <code>spools</code>: the same on Spoolman, with colour swatches, a long name that truncates and the link kept visible. Keyboard shots keep the filter field in view.",
      ],
    }),
};
