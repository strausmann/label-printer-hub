// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P2-4 — Snipe-IT page: one tab only (Connection). Shows how a page with a single tab looks.

import { note } from "../lib.mjs";
import { actionBar, connectionPanel, crumbs, pageHead, sealed, settingsFrame, tabBar } from "../parts.mjs";

export default {
  file: "p2-04-snipeit",
  title: "P2-4 Settings: Snipe-IT (single tab)",
  views: ["connection"],
  viewSpecs: [{ id: "connection", kb: true }],
  body: () =>
    settingsFrame(
      `<div class="col g16">${crumbs("snipeit", "Connection")}${pageHead("snipeit", "ok")}${tabBar("snipeit", "Connection")}
      <div role="status">${note("ok", "Connected", "Snipe-IT answered. Last checked 2 min ago.")}</div>
      <section class="panel col g16" aria-label="Connection">${connectionPanel("snipeit", { kb: "url", secret: sealed("API key") })}${actionBar()}</section></div>`,
      {
        notes: [
          "Decision: a page with one tab shows <strong>no tab bar</strong>. A lone tab is a control that does nothing and hints at tabs that do not exist. The breadcrumb still ends in <em>Connection</em>, and the route stays <code>/settings/integrations/snipeit/connection</code>, so every integration has the same addresses and adding a tab later (for example Snipe-IT labels) changes no link. Paperless looks the same.",
          "Everything else is identical to the other pages: state badge, link to the work page, the connection test result at the top, the sealed API key, Test connection and Save.",
        ],
      },
    ),
};
