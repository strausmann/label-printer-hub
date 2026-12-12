// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-2 — Spoolman page: tabs Connection and Labels, with the new authentication choice (#172).

import { btn, field, icon, input, note, seg } from "../lib.mjs";
import { actionBar, connectionPanel, crumbs, leaveDialog, pageHead, sealed, settingsFrame, tabBar } from "../parts.mjs";

// What the last connection test said, in words (and an icon, never colour alone).
const RESULT = {
  ok: ["ok", "Connected", "Spoolman answered. Last checked 2 min ago."],
  denied: ["bad", "Access denied — check username/password or key", "Spoolman answered with HTTP 401, so the address is right but the sign-in is not accepted. Last checked 2 min ago."],
  down: ["warn", "Not reachable", "No answer from spoolman.example.invalid within 10 seconds. Check the address and that Spoolman is running. Last checked 2 min ago."],
};
const result = (k) => (k ? `<div role="status">${note(RESULT[k][0], RESULT[k][1], RESULT[k][2])}</div>` : "");

const AUTH_HELP = {
  none: "The hub sends no sign-in. Use it when Spoolman is open inside your network.",
  basic: "The hub sends the username and password with every request. Use it when Spoolman sits behind a proxy that asks for a login.",
  header: "The hub adds this header to every request. Use it when a proxy expects a key in a header.",
};

function authBlock(mode, { kb = "", set = true } = {}) {
  const choice = field("Authentication", seg(["None", "Basic auth", "Key header"], { none: "None", basic: "Basic auth", header: "Key header" }[mode]), AUTH_HELP[mode]);
  const fields =
    mode === "basic"
      ? `<div class="grid2">${field("Username", input("spools", { kb: kb === "user" }))}</div>${sealed("Password", { set })}`
      : mode === "header"
        ? `<div class="grid2">${field("Header name", input("X-Access-Key", { mono: true, kb: kb === "header" }), "The name your proxy expects, for example X-Access-Key.")}</div>${sealed("Header value", { set })}`
        : "";
  return `<div class="col g16">${choice}${fields}</div>`;
}

function connection({ auth = "basic", status = "ok", locked = false, dirty = false, kb = "", webSet = false }) {
  return `${result(status)}<section class="panel col g16" aria-label="Connection">${connectionPanel("spoolman", { locked, webSet, kb: kb === "url" || kb === "web" ? kb : "", extra: authBlock(auth, { kb: kb === "user" || kb === "header" ? kb : "" }) })}${actionBar({ dirty })}</section>`;
}

const FIELDS = [["Nozzle temperature field", "nozzle_temperature"], ["Pressure advance field", "flowdynamics"], ["Flow ratio field", "flowrate"], ["Drying temperature field", "drying_condiftions_temp"], ["Drying time field", "drying_condiftions_time"]];
const labels = `<section class="panel col g16" aria-label="Labels"><div class="col g4"><h3 class="section">Label fields</h3><p class="muted">Keys of the extra fields in your Spoolman. The spool label reads them. The defaults match Spoolman's own field names, so most people change nothing here.</p></div>
  <div class="grid2">${FIELDS.map(([l, v], i) => field(l, input(v, { mono: true, kb: i === 0 }))).join("")}</div>
  ${field("Bar shows", seg(["Material", "Filament name"], "Material"), "What the black bar on the spool label shows.")}
  <div class="row g8 wrap-row stickybar">${btn("Save", "primary")}</div></section>`;

const view = (id, tab, inner, notes) => ({ id, tab, inner });
const V = {
  connection: { tab: "Connection", state: "ok", inner: connection({ auth: "basic", status: "ok" }) },
  header: { tab: "Connection", state: "ok", inner: connection({ auth: "header", status: "ok", dirty: true, kb: "header" }) },
  denied: { tab: "Connection", state: "denied", inner: connection({ auth: "basic", status: "denied", kb: "user" }) },
  unreachable: { tab: "Connection", state: "down", inner: connection({ auth: "none", status: "down", kb: "url" }) },
  labels: { tab: "Labels", state: "ok", inner: labels },
  locked: { tab: "Connection", state: "ok", inner: connection({ auth: "basic", status: "ok", locked: true, kb: "web", webSet: false }) },
  unsaved: { tab: "Connection", state: "ok", inner: connection({ auth: "header", status: "ok", dirty: true }) },
};
import { stateBadge } from "../parts.mjs";
void stateBadge;

export default {
  file: "p2-02-spoolman",
  title: "P2-2 Settings: Spoolman",
  views: Object.keys(V),
  viewSpecs: Object.keys(V).map((id) => ({ id, kb: id !== "unsaved" })),
  modalViews: ["unsaved"],
  body: () =>
    settingsFrame(
      Object.entries(V)
        .map(
          ([id, v]) =>
            `<div data-only="${id}" class="col g16">${crumbs("spoolman", v.tab)}${pageHead("spoolman", v.state)}${tabBar("spoolman", id === "unsaved" ? "Connection" : v.tab)}${v.inner}</div>`,
        )
        .join("") + `<div data-only="unsaved">${leaveDialog("the connection settings of Spoolman")}</div>`,
      {
        notes: [
          "Route per tab: <code>/settings/integrations/spoolman/connection</code> and <code>/settings/integrations/spoolman/labels</code>. Only tabs with content exist (Spoolman: Connection, Labels). \"Open Spoolman page\" goes to the work page <code>/integrations/spoolman</code>, which links back to these settings (#388).",
          "Authentication (#172): None, Basic auth (username and password) or Key header (a freely named header and its value). Password and header value are sealed like every secret: the field shows that a value exists, Replace opens an empty field, Clear removes it. The value is never shown.",
          "The test says one of three things in words: Connected, Access denied — check username/password or key (HTTP 401 or 403), Not reachable (network or timeout), with the time of the check. Views <code>denied</code> and <code>unreachable</code> show the last two.",
          "View <code>unsaved</code>: leaving a tab with edits asks first, inside the page (not a browser dialog), with three ways out. View <code>locked</code>: the address comes from an environment variable and is read-only; the other fields stay editable.",
          "Keyboard shots (390x500): the focused field stays in view, the tab bar gives way, and Test connection and Save stay pinned above the keyboard. The Label fields move here without the collapse: on their own tab there is nothing to fold away.",
        ],
      },
    ),
};
