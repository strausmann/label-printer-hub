// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pieces of the Settings › Integrations mockups (P2-1 to P2-4).
import { badge, btn, field, icon, input, note, seg, shell } from "./lib.mjs";

/** The four integrations. All hosts and names are invented. */
export const APPS = {
  snipeit: { name: "Snipe-IT", env: "SNIPEIT", host: "snipeit.example.invalid", web: "assets.example.invalid", tabs: ["Connection"] },
  grocy: { name: "Grocy", env: "GROCY", host: "grocy.example.invalid", web: "grocy.example.invalid", tabs: ["Connection", "Labels"] },
  spoolman: { name: "Spoolman", env: "SPOOLMAN", host: "spoolman.example.invalid", web: "", tabs: ["Connection", "Labels"] },
  paperless: { name: "Paperless", env: "PAPERLESS", host: "paperless.example.invalid", web: null, tabs: ["Connection"] },
};

/** The four states of an integration, in words and with an icon (never colour alone). */
export const STATE = {
  ok: ["Connected", "ok", "check"],
  denied: ["Access denied", "bad", "x"],
  down: ["Not reachable", "warn", "warn"],
  none: ["Not set up", "plain", "info"],
};
export const stateBadge = (k) => badge(STATE[k][0], STATE[k][1], STATE[k][2]);

const SECTIONS = ["General", "Printers", "Integrations", "Access and keys", "Jobs", "System"];

/** The Settings page: title, section navigation (scrolls sideways on a phone) and the section's content. */
export function settingsFrame(content, { notes = [], active = "Integrations" } = {}) {
  const nav = SECTIONS.map((s) => `<li><a href="#"${s === active ? ' class="on" aria-current="page"' : ""}>${s}</a></li>`).join("");
  return shell({
    active: "Settings",
    tab: "",
    content: `<div class="col g24"><h1 class="title">Settings</h1><div class="slayout"><nav class="snav" aria-label="Settings sections"><ul>${nav}</ul></nav><div class="sbody">${content}</div></div></div>`,
    notes,
  });
}

/** Settings › Integrations › Spoolman › Connection. The last crumb is the page; the path above it is links. */
export function crumbs(app, tab) {
  const a = (t) => `<a href="#">${t}</a>`;
  return `<nav class="crumbs" aria-label="Breadcrumb">${a("Settings")}<span class="sep" aria-hidden="true">›</span>${a("Integrations")}<span class="sep" aria-hidden="true">›</span>${a(APPS[app].name)}<span class="sep" aria-hidden="true">›</span><span aria-current="page">${tab}</span></nav>`;
}

/** Name, state and the link back to the integration's work page (#388). */
export function pageHead(app, state) {
  const n = APPS[app].name;
  return `<header class="row between wrap-row g16"><div class="row g12 wrap-row"><h2 class="title">${n}</h2>${stateBadge(state)}</div>${btn(`Open ${n} page`, "", "link")}</header>`;
}

/** The tab bar of an integration page. Only tabs that have content; with one tab there is no bar (see README). */
export function tabBar(app, current) {
  const tabs = APPS[app].tabs;
  if (tabs.length < 2) return "";
  return `<nav class="tabs" aria-label="${APPS[app].name} sections">${tabs.map((t) => `<a class="t${t === current ? " on" : ""}" href="#"${t === current ? ' aria-current="page"' : ""}>${t}</a>`).join("")}</nav>`;
}

export const lockedInput = (v, envName) =>
  `<div class="input locked"><span class="mono wrap" style="font-size:13px">${v}</span><span class="lockline">${icon("lock", 16)}Set by ${envName}</span></div>`;

/** A secret field: shows only that a value exists (Replace / Clear), or an empty field when none is saved. */
export function sealed(label, { set = true, hint = "", kb = false } = {}) {
  const body = set
    ? `<div class="row g8 wrap-row sealed"><div class="input">${icon("lock", 16)}<span>Saved. The value is never shown.</span></div>${btn("Replace")}${btn("Clear")}</div>`
    : input("Not set", { ph: true, kb });
  return field(label, body, hint);
}

/** The connection form shared by all four integrations. `rows` are extra fields (authentication, labels, …). */
export function connectionPanel(app, { locked = false, webSet = true, extra = "", secret = "", kb = "" } = {}) {
  const a = APPS[app];
  const url = locked ? lockedInput(`http://${a.host}:8080`, `LABELYARD_${a.env}_URL`) : input(`http://${a.host}:8080`, { kb: kb === "url" });
  const web =
    a.web === null
      ? ""
      : `<div class="col g8">${field("Public web address", input(webSet ? `https://${a.web}` : "https://", { ph: !webSet, kb: kb === "web" }), `The address people reach ${a.name} on. The hub builds the links in the app from it, and — once it is set — the QR codes on printed labels too. Empty: no link is shown, and printed codes keep working as they do now.`)}
        ${webSet ? `<p class="small muted">Links open on <span class="mono" style="color:var(--ink)">${a.web}</span></p>` : ""}
        ${webSet ? `<div>${btn("Clear")}</div>` : ""}</div>`;
  return `<div class="col g16">
    ${field("Address the hub uses", url, `The base address of ${a.name}, without /api, for example https://${a.host}. Internal. Only admins see this address.`)}
    ${web}${extra}${secret}
    ${field("Timeout (seconds)", `<div class="narrow">${input("10", { kb: kb === "timeout" })}</div>`)}
  </div>`;
}

/** Test and Save. Sticks to the bottom edge while the on-screen keyboard is open. */
export function actionBar({ dirty = false } = {}) {
  return `<div class="row g8 wrap-row stickybar">${btn("Test connection")}${btn("Save", "primary")}${dirty ? badge("Unsaved changes", "warn", "pencil") : ""}</div>`;
}

export const leaveDialog = (what) => `<div class="scrim" role="alertdialog" aria-modal="true" aria-labelledby="lv-h" aria-describedby="lv-d"><div class="dialog">
  <header><h2 id="lv-h">Leave without saving?</h2></header>
  <div class="body"><p id="lv-d">You changed ${what} and did not save it. If you leave this tab now, the changes are lost.</p></div>
  <footer>${btn("Discard changes", "danger")}${btn("Save and leave")}${btn("Keep editing", "primary")}</footer></div></div>`;

export { seg, note };
