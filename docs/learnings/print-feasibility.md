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
| P-touch 12 mm TZe (PT-P750W) | `qr_two_lines`: QR 66 × 66 dots at x=2, y=2, text from x=72 | **Printed** — a phone scans it reliably | 2026-06-04 four-variant smoke test, winner V4; values in [#101](https://github.com/strausmann/labelyard/issues/101) |
| P-touch 12 mm TZe | Full URL, code over the tape height next to two text lines | **Printed** — a phone read it on the first try | 2026-12-09, [#503 comment](https://github.com/strausmann/labelyard/issues/503#issuecomment-7546639905) |
| P-touch 12 mm TZe | QR drawn on a 300 dpi canvas (106 px high) and scaled down | **Printed, failed** — the top 2–3 modules were cut off, not scannable | 2026-06-03; fixed by rendering at the printer's 180 dpi (70 dots) |
| P-touch 18 mm and 24 mm TZe | `qr_two_lines` | **Calculated** — geometry scaled from 12 mm by dot ratio, not smoke-tested yet | `TAPE_GEOMETRY`, [#101](https://github.com/strausmann/labelyard/issues/101) |
| QL 62 mm DK roll | Three across-width presets, QR 18.8 or 21.9 mm | **Printed** — scanned reliably, see [below](#ql-62-mm-across-the-tape-width) | 2026-11-09, [#258](https://github.com/strausmann/labelyard/issues/258) |
| QL 12 mm DK roll | Text and QR with two lines | **Open** — not printed yet | [#381](https://github.com/strausmann/labelyard/issues/381) |
| P-touch 9 mm TZe | Full Spoolman link | **Decided**, not printed yet | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md) |
| P-touch 6 mm TZe | Spoolman short code `WEB+SPOOLMAN:S-<id>` (QR version 1) | **Decided**, decoded from the rendered bitmap by `test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes` in `backend/tests/unit/services/test_spool_label_narrow.py`; not printed yet | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md) |
| P-touch 6 mm TZe | Full URL | **Not feasible (calculated)** — fewer than one dot per module | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md), rejected alternatives |
| P-touch 3.5 mm TZe | — | No QR code | [ADR 0071](../decisions/0071-spool-labels-offer-only-spool-layouts.md); `test_on_3_5_mm_there_is_no_qr_code_and_the_text_starts_at_the_front` |

## QL 62 mm across the tape width

Status: **Printed** on a QL-820NWB with 62 mm DK endless tape on 2026-11-09 ([#258](https://github.com/strausmann/labelyard/issues/258)). The text runs across the tape and the label length follows the content. The maintainer chose Compact as the preferred layout (a saved layout with a preview); the other two stay available as templates.

| Preset | Preview | QR code | QR quiet zone along the feed | Layout margin along the feed | Feed margin sent | Content length |
|---|---|---|---|---|---|---|
| Compact (preferred) | ![Compact preview](img/ql62-across-compact.png) | 18.8 mm (6 px modules, QR version 3) | 2 modules | 0 mm | 0 dots | 16.8 mm |
| Small QR | ![Small QR preview](img/ql62-across-small-qr.png) | 18.8 mm | 4 modules | 0.5 mm | 12 dots | 19.8 mm |
| Standard | ![Standard preview](img/ql62-across-standard.png) | 21.9 mm (QR budget 42 % of the width; the 7 px modules x 37 = 259 px come to 37 %) | 4 modules | 2 mm | 35 dots (`brother_ql` default) | 26.0 mm |

Common to all three:

- The width across the tape is exactly `dots_printable[0]` = 696 px at 300 dpi, so `brother_ql` never resizes the image.
- The QR code is on the left. Every module is a whole number of device pixels. The quiet zone across the width is 4 modules.
- The text block sits to the right of the QR code: the code (asset tag) in IBM Plex Mono Bold, largest; the title in Atkinson Hyperlegible Next Bold; the model in Atkinson Hyperlegible Next Regular; the serial in IBM Plex Mono.
- Text is rendered in greyscale and then thresholded at about 55 % ink.
- Within a preset the QR size is fixed per tape width. More text makes the label longer and never makes the QR smaller (maintainer decision).

Findings (both resolved by four prints in a row on 2026-11-09):

- **Feed:** the QL-820NWB keeps about 3 mm of feed at each end whatever feed margin is sent (35, 12 or 0 dots). The labels only got shorter by the layout margin removed in the image. Keep the `brother_ql` default feed margin, since sending less has no effect, and minimise only the layout margin and the quiet zone along the feed. Minimum label length is the content plus about 2 × 3 mm.
- **Scanning:** all four printed QR codes scanned reliably with a phone, including Compact with its 2-module quiet zone along the feed. Compact keeps 2 modules along the feed and 4 across the width.

The preview images are the approved spike output. The golden images in `backend/tests/fixtures/ql_layout/` share their dimensions (696 × 198, 234 and 307 px) but differ in the text area, so they are not a substitute.

## Text

| Medium | Font size | Status | Evidence |
|---|---|---|---|
| P-touch 12 mm TZe | Identifier 22 px, title 18 px (DejaVu Sans) | **Printed** — both easy to read | 2026-06-04 smoke test, V4 |
| Any | Font size without a TrueType font in the image | **Printed, failed** — Pillow falls back to a fixed bitmap font and ignores the size | 2026-06-04; the image ships `fonts-dejavu-core` |

## Feed between labels

| Way of printing | Blank tape | Status |
|---|---|---|
| One print call per label (PT-P750W) | about 22.5 mm before every label | **Printed** — 2026-06-04 |
| All labels of a batch in one print call, half-cut between them | about 5 mm between labels | **Printed** with the Brother iOS app as reference — 2026-06-04 |
| QL-820NWB, 62 mm DK endless tape, any feed margin sent (35, 12 or 0 dots) | about 3 mm at each end, so the minimum label length is the content plus about 2 × 3 mm | **Printed** — four prints in a row, 2026-11-09, see [QL 62 mm across the tape width](#ql-62-mm-across-the-tape-width) |

## Open checks

Print these when the hardware is at hand, then move the row above to **Printed**:

- 9 mm TZe with a full Spoolman link — does a phone read it?
- 6 mm TZe with the short code — do Spoolman and a scanner read it?
- 18 mm and 24 mm TZe with `qr_two_lines` — do the scaled values hold?
- QL 12 mm DK roll ([#381](https://github.com/strausmann/labelyard/issues/381)).
