<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# What prints on which medium

This file answers one question: **what can be printed, and read back, on which medium?** It holds the results of real prints, so the same question is not settled again in every issue.

It is **mandatory reading** before choosing a layout, a QR payload or a font size for a medium. When a print on real hardware confirms or refutes something, add it here in the same PR.

Each entry says how it is known:

- **Printed** — printed on real hardware and checked (scanned, measured or read).
- **Decided** — an ADR or issue fixed it, but nobody has printed it yet.
- **Calculated** — follows from the dot counts below, not from a print.

## Printable height per medium

The printable height in dots limits everything else. At 180 dpi one dot is about 0.14 mm. Source: `PT_TZE_TAPES` and `PT_HS_2_1_TAPES` in `backend/app/printer_models/pt.py`.

| P-touch tape | Laminated (TZe) | Heat-shrink 2:1 |
|---|---|---|
| 3.5 mm (`width_mm=4`) | 24 dots | — |
| 6 mm | 32 dots | 28 dots |
| 9 mm | 50 dots | 48 dots |
| 12 mm | 70 dots | 66 dots |
| 18 mm | 112 dots | 106 dots |
| 24 mm | 128 dots | 128 dots |

QL rolls: see `dots_printable` in `backend/app/printer_models/ql.py`.

## QR codes

A QR code of version *v* is `17 + 4v` modules wide. Every module needs at least one whole printer dot, better two. A longer payload needs a higher version, so more modules must fit into the same height.

| Medium | QR content | Status | Evidence |
|---|---|---|---|
| P-touch 12 mm TZe | Full URL, code over the tape height next to two text lines | **Printed** — a phone read it on the first try | 2026-12-09, [#503 comment](https://github.com/strausmann/labelyard/issues/503#issuecomment-7546639905) |
| P-touch 9 mm TZe | Full Spoolman link | **Decided**, not printed yet | ADR 0071 (milestone 1.8.0) |
| P-touch 6 mm TZe | Spoolman short code `WEB+SPOOLMAN:S-<id>` (QR version 1) | **Decided**, decodes in the render test, not printed yet | ADR 0071 |
| P-touch 6 mm TZe | Full URL | **Not feasible (calculated)** — fewer than one dot per module | ADR 0071, rejected alternatives |
| P-touch 3.5 mm TZe | — | No QR code | ADR 0071 |

## Open checks

Print these when the hardware is at hand, then move the row above to **Printed**:

- 9 mm TZe with a full Spoolman link — does a phone read it?
- 6 mm TZe with the short code — do Spoolman and a scanner read it?
