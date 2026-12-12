// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-1 — Settings › Integrations as an overview: one tile per integration.

import { badge, btn, icon, note } from "../lib.mjs";
import { APPS, settingsFrame, stateBadge } from "../parts.mjs";

const tile = (app, { state, checked, web, lockedBy = "", fresh = false }) => {
  const a = APPS[app];
  const webRow = a.web === null ? "Not needed" : web ? `<span class="mono trunc" title="https://${a.web}">${a.web}</span>` : "Not set. No links are shown";
  return `<li class="itile"><div class="row between wrap-row g8"><h3 class="section">${a.name}</h3>${stateBadge(state)}</div>
    <dl class="kv"><dt>Last check</dt><dd>${fresh ? "None yet" : checked}</dd><dt>Public web address</dt><dd>${webRow}</dd></dl>
    ${lockedBy ? `<p class="lockline">${icon("lock", 16)}Address set by ${lockedBy}</p>` : ""}
    <div class="foot">${fresh ? btn("Set up", "primary") : btn("Settings")}</div></li>`;
};

const mixed = [
  ["snipeit", { state: "ok", checked: "2 min ago", web: true }],
  ["grocy", { state: "denied", checked: "2 h ago", web: true }],
  ["spoolman", { state: "down", checked: "Yesterday 14:02", web: false }],
  ["paperless", { state: "none", checked: "", fresh: true }],
];

const clients = `<section class="col g12"><h2 class="section">Clients</h2><p class="muted">Other apps that print through this hub. They are recognised by the name of their API key.</p>
  <ul class="col g8">${[["Grocy kiosk", "print", "Last used 2 h ago"], ["Spool scanner", "print", "Last used 28 Nov, 09:15"]]
    .map(([n, s, l]) => `<li class="panel row wrap-row g16" style="padding:12px 16px"><span class="bold" style="min-width:8rem">${n}</span><span class="badge plain">${s}</span><span class="small muted">${l}</span></li>`).join("")}</ul></section>`;

const list = (rows) => `<ul class="itiles" aria-label="Integrations">${rows.map(([a, o]) => tile(a, o)).join("")}</ul>`;

export default {
  file: "p2-01-integrations-overview",
  title: "P2-1 Settings: Integrations overview",
  views: ["default", "fresh", "locked"],
  viewSpecs: [{ id: "default" }, { id: "fresh" }, { id: "locked" }],
  body: () =>
    settingsFrame(
      `<div class="col g24"><div class="col g8"><h2 class="title">Integrations</h2><p class="muted">Connect the apps that labels are made from. Open an integration to change its connection, its public web address and its labels.</p></div>
      <div data-only="default">${list(mixed)}</div>
      <div data-only="fresh" class="col g16">${note("info", "Nothing connected yet", "Set up the apps your labels come from. Each one takes an address and, usually, a key.")}${list(mixed.map(([a]) => [a, { state: "none", fresh: true }]))}</div>
      <div data-only="locked">${list(mixed.map(([a, o]) => [a, a === "snipeit" ? { ...o, lockedBy: "LABELYARD_SNIPEIT_URL" } : o]))}</div>
      ${clients}</div>`,
      {
        notes: [
          "Replaces the one long page. The tile's state is the last connection test, in words with an icon: Connected, Access denied (the address answers, the sign-in is refused), Not reachable (no answer) and Not set up. \"Last check\" uses the same time format as Recent jobs (P2-5).",
          "View <code>fresh</code>: nothing set up, the tile button reads Set up. View <code>locked</code>: the Snipe-IT address comes from an environment variable; its tile says so, and its page shows the field read-only.",
          "The Clients list moves here unchanged, below the tiles. Phone: one column; the Settings section navigation scrolls sideways.",
        ],
      },
    ),
};
