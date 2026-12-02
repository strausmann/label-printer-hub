<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0035 — The cut between labels follows the printer's setting

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** maintainer

## Context

A P-touch printer can cut between two labels of a run in two ways: a full cut, or a half cut that keeps the labels on one strip. The printer form has had a setting for it since 1.7: **Half cut by default** (`cut_defaults.half_cut`, Settings › Printers). No print path read it. The batch route (the cart) half-cut every batch on a PT printer, whatever the setting said; the single print and the webhook labels never half-cut unless the request asked. A printer with the setting off, which is the default of a new printer, still got half cuts in its batches ([#456](https://github.com/strausmann/labelyard/pull/456)).

A model with a full cutter only, the PT-D600, makes it worse. A half cut sent to it switches the auto cut off, so a batch comes out as one uncut strip.

The decision register had D11, "No global part-size or half-cut setting in the foundation". That was right for the foundation; the per-printer setting that followed was never wired to a print.

## Decision

**The cut between the labels of a print is one rule, written once, and every tape route uses it.**

1. An explicit value in the API request wins (`half_cut_override` of a batch, `options.half_cut` of a print).
2. Else the printer's **Half cut by default**.
3. Else a full cut.
4. Never a half cut where the backend or the driver has no half cutter (QL printers, the PT-D600), whatever the request or the setting says.
5. The printer's default cuts between labels, so a print of one label is cut fully. An explicit value is taken as asked.
6. A stored job keeps the cut resolved when it was submitted. A retry, a reprint and a restart recovery replay it and never decide again from the current setting.
7. In a batch the last label always ends with a full cut when auto cut is on; half cuts only fall between labels. On a PT printer our own backend enforces this, not the `ptouch` library's `print_multi`, which gives the last label the same flags as the others ([#479](https://github.com/strausmann/labelyard/pull/479)).

One function, `resolve_half_cut` in `backend/app/services/cut_resolution.py`, carries the rule. The batch route, the print service (single print, webhook labels, the deferred Grocy label) and the retry path call it; no route has its own `if`.

## Options considered

### Option A — one resolver for every route (what we picked)
- Pros: the setting does what its label promises on every print; the rule is in one place and a new route cannot forget it.
- Cons: a behaviour change for printers whose batches were half-cut by accident.

### Option B — fix the batch route only
- Pros: the smallest change.
- Cons: the setting promises a default for every print. The single print and the webhook would keep ignoring it, and the next route would repeat the bug.

### Option C — a cut choice per job in the web UI and per template now
- Pros: the most control.
- Cons: a UI and layout change of its own. Deferred to 1.9.0 ([#477](https://github.com/strausmann/labelyard/issues/477)); the API can override per print today.

## Consequences

- **Behaviour change.** A batch on a PT printer with the setting off is now cut fully. With the setting on, a batch of several labels, and a print of several labels from any route that submits more than one, gets half cuts as before.
- The webhook and Grocy labels are single labels and stay fully cut; they follow the setting as soon as a route submits several.
- `PrintOptions.half_cut` is `null` by default; the OpenAPI description says so. An explicit `true` or `false` behaves as before, except that it is now ignored on a printer without a half cutter.
- The web UI cannot choose per print yet. The form help text says the default applies to every print and the API can override it.
- Supersedes the half-cut part of D11. D11's register row stays untouched; the new row D39 carries the supersession.

## References

- Pull request: [#456](https://github.com/strausmann/labelyard/pull/456)
- Follow-up: [#477](https://github.com/strausmann/labelyard/issues/477) (per job and per template, 1.9.0)
- Register: D11, D39
