// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// N1 — Sign-in on a fresh install: where the first key comes from (newcomer walkthrough, item 7).

import { btn, field, icon, input, mockNotes, note } from "../lib.mjs";

const CMD = "docker compose exec labelyard labelyard admin create-key --scope admin --name first-admin";

const firstRun = `<section class="first col g8" aria-labelledby="first-heading" data-only="default">
  <h2 id="first-heading" class="bold">No key exists yet</h2>
  <p>This hub has no admin key. Create the first one on the machine that runs the hub:</p>
  <div class="cmd"><code>${CMD}</code></div>
  <div class="row g8 wrap-row">${btn("Copy command", "sm", "document")}<a class="small" href="#">How the first sign-in works ${icon("external", 14)}</a></div>
  <p class="small muted">It prints the key once. Paste it above to sign in.</p>
</section>`;

const bootstrap = `<div data-only="bootstrap">${note("info", "First sign-in", "Sign in with the one-time key set in <code>LABELYARD_BOOTSTRAP_ADMIN_KEY</code>. It can only create the first admin key; remove the variable afterwards.")}</div>`;

const keys = `<p class="small muted" data-only="keys">No key? Ask the person who runs this hub.</p>`;

export default {
  dir: "newcomer",
  file: "n01-sign-in-first-run",
  title: "N1 Sign-in on a fresh install",
  views: ["default", "bootstrap", "keys"],
  viewSpecs: [{ id: "default" }, { id: "bootstrap" }, { id: "keys" }],
  css: `.signin{min-height:100vh;display:flex;align-items:flex-start;justify-content:center;padding:96px 16px 48px}
.card{width:min(100%,28rem);border:1px solid var(--line);border-radius:var(--r-3);background:var(--surface);padding:24px;display:flex;flex-direction:column;gap:20px}
.card h1{font-size:28px;font-weight:700;line-height:1.15}
.first{padding-top:20px;border-top:1px solid var(--line)}
.cmd{background:var(--sunken);border-radius:var(--r-2);padding:12px;overflow-x:auto}
.cmd code{white-space:pre-wrap;word-break:break-word;font-size:13px}
@media (max-width:600px){.signin{padding-top:32px}}`,
  body: () => `<main class="signin"><div class="card">
  <div class="col g4"><h1>Labelyard</h1><p class="muted">The self-hosted Label Printer Hub for all your labels</p></div>
  <p>Sign in with an API key that has print or admin scope.</p>
  ${field("API key", input("", { ph: true }))}
  ${btn("Sign in", "primary")}
  ${firstRun}${bootstrap}${keys}
  <a class="small" href="#">Source code</a>
</div></main>
${mockNotes([
  "Item 7 of the newcomer walkthrough: the sign-in page said nothing about where a key comes from on a fresh install.",
  "View <code>default</code>: no enabled admin key exists and no bootstrap key is set. Needs a new public field in <code>/api/v1/info</code>, <code>auth.first_run</code> (true while no enabled admin key exists); it says no more than <code>bootstrap_open</code> already does. The block shows the CLI command from the docs with a copy button and a link to the install guide.",
  "View <code>bootstrap</code>: <code>bootstrap_open</code> is true; the note says which key to use and that it only creates the first admin key.",
  "View <code>keys</code>: a hub that has keys; one quiet line, nothing about the container.",
])}`,
};
