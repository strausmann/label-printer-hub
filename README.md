<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/labelyard/lockup-dark.svg">
    <img src="docs/brand/labelyard/lockup.svg" alt="Labelyard" width="420">
  </picture>
</p>

# Labelyard

**The self-hosted Label Printer Hub for all your labels.**

Formerly *Label Printer Hub*. The new name changes no data and no API path; see the [upgrade guide](https://labelyard.app/admin/upgrades/).

Website: <https://labelyard.app>

[![CI](https://github.com/strausmann/labelyard/actions/workflows/ci.yml/badge.svg)](https://github.com/strausmann/labelyard/actions/workflows/ci.yml)
[![CodeQL](https://github.com/strausmann/labelyard/actions/workflows/codeql.yml/badge.svg)](https://github.com/strausmann/labelyard/actions/workflows/codeql.yml)
[![codecov](https://codecov.io/github/strausmann/labelyard/graph/badge.svg)](https://codecov.io/github/strausmann/labelyard)
[![CLA assistant](https://cla-assistant.io/readme/badge/strausmann/labelyard)](https://cla-assistant.io/strausmann/labelyard)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-yellow.svg)](https://conventionalcommits.org)
[![semantic-release](https://img.shields.io/badge/%20%20%F0%9F%93%A6%F0%9F%9A%80-semantic--release-e10079.svg)](https://github.com/semantic-release/semantic-release)
[![GitHub Issues](https://img.shields.io/github/issues/strausmann/labelyard)](https://github.com/strausmann/labelyard/issues)

> Self-hosted print server for Brother PT-Series and QL-Series label printers and for page printers over IPP (label sheets). Pull-mode (scan a barcode, print) and push-mode (Spoolman/Grocy webhooks). Integrates with Snipe-IT, Grocy and Spoolman. Plugin-based architecture for additional printer models. Installable as a PWA on a phone.

## Features

**Printers**
- **Tape and label printers** — Brother PT-Series (P-touch tape) and QL-Series (DK rolls), several at once
- **Page printers over IPP** — any office printer that speaks IPP prints label sheets, no print dialog, no driver
- **Added in the UI** (Settings > Printers) while the hub runs, no restart and no environment variables
- **Live status** — ready, printing, cover open, tape empty, toner levels; pages update without reloading (Server-Sent Events)
- **Tape detection** from the Brother status block: the hub knows which tape width is loaded

**Printing**
- **Pull-mode** — open the web UI on your phone, scan a barcode, print
- **Push-mode** — Spoolman and Grocy webhooks print a label automatically
- **Preview before printing**, layout and copies per label, a cart for printing many labels at once
- **Print queue** per printer: pause, resume, cancel, retry; an interrupted tape run stops at the unknown part and offers continue or reprint

**Label sheets**
- **39 sheet types included** (Avery, Avery Zweckform, Herma, Endisch; A4 and US Letter), more can be created or imported
- **Partly used sheets** — every sheet gets a code; the hub remembers which cells are used and prints only onto free ones
- **Calibration** per printer and tray: print a test page, read the offsets, the hub corrects every print

**Integrations**
- **Snipe-IT** (assets), **Grocy** (products), **Spoolman** (3D-printer filament spools): look an item up by its ID or barcode and print its label

**Running it**
- **One container**, multi-arch (amd64, arm64), on GHCR and Docker Hub
- **Installable on a phone** (PWA), also behind single sign-on
- **Versioned REST API** under `/api/v1/` with an interactive reference at `/docs`; API keys with scopes and per-printer restrictions
- **Pluggable** — a new printer model is one Python file in `backend/app/printer_models/`

## Screenshots

Every screenshot follows the colour scheme of your system (light or dark).

### Overview

The start page. **Printing now** shows the running jobs, **Needs attention** lists failed jobs and printers with a problem, **Material** shows the tape, paper or toner each printer holds. Below are all printers with their state. The **Scan** button opens the camera and looks up the scanned barcode; the search field finds items in the integrations.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/overview-dark.png">
    <img src="docs/screenshots/overview-light.png" alt="The overview: what is printing, what needs attention, the material in the printers and every printer at a glance.">
  </picture>
</p>

### Printers

All printers with their state and the loaded material. Admins add, change and disable printers under Settings > Printers.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/printers-dark.png">
    <img src="docs/screenshots/printers-light.png" alt="The printers, each with its status and the tape or paper it holds.">
  </picture>
</p>

### Printer details

One printer: its state, the loaded tape (after a roll change the hub asks for the tape colour, since the printer does not report it), the connection, the calibration and the queue. **Test print** prints a sample label, **Pause** holds the queue.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/printer-detail-dark.png">
    <img src="docs/screenshots/printer-detail-light.png" alt="One printer: status, tape roll, connection and queue.">
  </picture>
</p>

### Jobs

Every print job, filtered by state (queued, printing, done, failed, cancelled). A failed job shows why it failed and can be retried.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/jobs-dark.png">
    <img src="docs/screenshots/jobs-light.png" alt="The jobs, filtered by state, with the reason of a failed one.">
  </picture>
</p>

### Printing one item

An item from an integration (here Snipe-IT): a preview of the label, the printer, the layout and the number of copies. **Print now** prints at once, **Add to cart** collects it for later.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/print-dialog-dark.png">
    <img src="docs/screenshots/print-dialog-light.png" alt="Printing one item: preview, printer, layout and copies.">
  </picture>
</p>

### Cart and printing onto a sheet

The cart collects labels from several items and prints them together: on a tape printer one after the other, on a page printer onto a sheet. For a sheet you choose the sheet type, the tray and the sheet; scan the code on a partly used sheet and the hub prints only onto its free cells.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/cart-sheet-dark.png">
    <img src="docs/screenshots/cart-sheet-light.png" alt="The cart printed onto a partly used sheet of labels.">
  </picture>
</p>

### Sheets

The sheets in use, each with its code, its type and how many cells are used. Used-up and discarded sheets are hidden unless you ask for them. **New sheet** registers a fresh sheet.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sheets-dark.png">
    <img src="docs/screenshots/sheets-light.png" alt="The label sheets in use, with how many cells are used and free.">
  </picture>
</p>

### Sheet archive

The catalogue of sheet types: search by product code, filter by page size, vendor and label size. Each type keeps its measurements as versions. **New type** enters the measurements of a sheet that is not listed, **Import type** loads one exported from another hub.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sheet-archive-dark.png">
    <img src="docs/screenshots/sheet-archive-light.png" alt="The archive of sheet types with their measurements and versions.">
  </picture>
</p>

### Sheet code in the margin

A sheet type says where in the margin its sheet code goes: the band, the end it starts from and the offset, in steps of 0.5 mm. Areas the vendor printed on the front of the sheet, a logo or a product line, are entered in **Edit details** or taken from a vendor preset; the hub keeps the code, its QR code and the feed mark out of them. The type page shows, per page printer, whether the code fits and why not, and checks it again on another tray of that printer.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sheet-code-dark.png">
    <img src="docs/screenshots/sheet-code-light.png" alt="The sheet code of a type: band, start and offset, a list of the page printers with fits or does not fit, and the sheet front with the code outlined.">
  </picture>
</p>

### Sheet code on the back

Where the sheet code goes is a setting of the sheet type: the margin, a reserved cell, or the back of the liner. A sheet without a usable margin, such as Avery Zweckform 3490, gets its code on the back: the hub asks you to turn the sheet over, prints the code into a free strip of the vendor print and asks you to check it before the code counts as printed.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/activate-back-side-dark.png">
    <img src="docs/screenshots/activate-back-side-light.png" alt="Activating a 3490 sheet: turn it over, load it top edge first, and the question how the tray takes paper.">
  </picture>
</p>

### Calibration

Page printers rarely print exactly where the page says. Choose printer and tray, print the calibration page onto a real sheet, read the offsets from its scales and enter them; the hub then moves every print on that tray by the opposite amount.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/calibration-dark.png">
    <img src="docs/screenshots/calibration-light.png" alt="Calibration: measure how far a page printer is off and the hub corrects every print.">
  </picture>
</p>

How to read the calibration page: the guide in step 2 explains one crossing, which crossings to read and what the signs mean, and links to the same page on [labelyard.app](https://labelyard.app/using/calibration/).

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/calibration-guide-dark-phone.png">
    <img src="docs/screenshots/calibration-guide-light-phone.png" width="320" alt="The reading guide of the calibration page on a phone: the drawing of one crossing with its scale, and the legend.">
  </picture>
</p>

### Grocy's own labels

Grocy can send its own labels (products, stock entries, chores, batteries and recipes) to the hub. Under **Settings > Integrations** you switch this on, choose the default printer and a layout and printer for each label type, and copy the lines for Grocy's `config.php`.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/grocy-labels-dark.png">
    <img src="docs/screenshots/grocy-labels-light.png" alt="Grocy labels: the switch, the default printer and a layout and printer for each label type.">
  </picture>
</p>

### Public web address of an integration

Snipe-IT, Grocy and Spoolman each have a **Public web address** under **Settings > Integrations**: the address people open, which is often not the one the hub uses. The "Open in …" link on an item and, once it is set, the QR codes on printed labels use it. Without it no link is shown and printed codes stay as they are.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/web-address-dark.png">
    <img src="docs/screenshots/web-address-light.png" alt="The Snipe-IT card on the integrations page: the public web address, the badge Links shown, and the host the links open on.">
  </picture>
</p>

### Spoolman spool labels

A Spoolman spool prints as a **Spool label** in three layouts: **Classic** (QR code on the left, up to five lines of text: vendor, colour, spool ID with material, nozzle and bed temperature), **Tower** (QR code on top, the lines centred below it) and **Swatch** (the colour swatch label: vendor, material bar, colour, print settings, spool values and a QR code). Classic is on every P-touch tape from 12 mm, every QL DK roll from 29 mm and on sheet cells; Tower is on P-touch tape from 18 mm, on 62 and 102 mm QL tape and on sheet cells; Swatch is on QL DK rolls from 29 to 102 mm and on sheet cells ([details](https://labelyard.app/integrations/spoolman/)).

<p>
  <img src="docs/screenshots/spoolman-swatch-samples.png" alt="Spoolman spool labels Classic and Tower for two sample spools on 62 mm QL tape and 24 mm P-touch tape">
</p>

<p>
  <img src="docs/screenshots/spoolman-swatch-label-samples.png" alt="Spoolman swatch labels for two sample spools on four media: L4737REV sheet without footer, 62 mm QL tape with footer, and the short label on L4736REV and 6121">
</p>

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/spool-label-dark.png">
    <img src="docs/screenshots/spool-label-light.png" alt="A Spoolman spool in the item view with the Classic spool label previewed for 62 mm tape.">
  </picture>
</p>

The Spoolman page lists every spool, newest first, and finds them by vendor, filament, material, location, lot or an ID range such as `41-50`. Tick several, pick the printer, the layout and the copies while the preview shows the label, and put them all into the cart in one go; each cart line keeps its own layout.

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/spool-list-dark.png">
    <img src="docs/screenshots/spool-list-light.png" alt="The Spoolman page: the spool list with two spools ticked, the layout and copies, and the label preview for the P-touch.">
  </picture>
</p>

### On a phone

The same pages adapt to a phone held next to the printer. **Menu** at the top left opens every area, calibration, the settings and the integrations included. The magnifier at the top opens the search.

| Overview | Printer details | Sheets | Menu | Search |
|:---:|:---:|:---:|:---:|:---:|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/overview-dark-phone.png"><img src="docs/screenshots/overview-light-phone.png" alt="The overview on a phone." width="240"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/printer-detail-dark-phone.png"><img src="docs/screenshots/printer-detail-light-phone.png" alt="One printer on a phone." width="240"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/sheets-dark-phone.png"><img src="docs/screenshots/sheets-light-phone.png" alt="The sheets on a phone." width="240"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/phone-menu-dark-phone.png"><img src="docs/screenshots/phone-menu-light-phone.png" alt="The phone menu with every area of the hub." width="240"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/phone-search-dark-phone.png"><img src="docs/screenshots/phone-search-light-phone.png" alt="The search dialog on a phone, with a sheet type typed." width="240"></picture> |

## Roadmap

What comes next, by release. Each release is a [GitHub milestone](https://github.com/strausmann/labelyard/milestones) and ships when all its issues are closed; the order within the list can still change. What earlier releases brought is on the [Releases page](https://github.com/strausmann/labelyard/releases) and in the [CHANGELOG](CHANGELOG.md).

| Release | Main content |
|---|---|
| [1.8.0](https://github.com/strausmann/labelyard/milestone/8) | Sheets and calibration: the sheet ID placed around the vendor's **preprinted keep-out zones**, a **sheet-type catalog** (a fresh install starts empty and adds types with one click), calibration runs with a print number and cell QR codes, check passes and a history you can restore, a probe print and a measurement sheet, a print record per cell, freeing the cells of a failed job, limits for the sheet archive; a public web URL for integration links; the **Brother QL-1110NWB** with DK rolls from 12 to 102 mm; written highlights in the release notes |
| [1.9.0](https://github.com/strausmann/labelyard/milestone/9) | **Calibration from photos of the calibration page**; a **print inbox** other apps can fill (including Fridge Assistant); **Kept**; integrations: free-text search and search across all of them, item details before printing, links into the apps, a list per integration with bulk printing, Snipe-IT locations and new assets, **Paperless-ngx** ASN labels on sheets, Grocy pantry stickers and built-in layouts, Spoolman labels from its own label editor, automatic labels for new spools, colour samples and authentication; rolls and tapes registered by QR code with their consumption; a settings page with a tab per integration |
| [1.10.0](https://github.com/strausmann/labelyard/milestone/10) | Printers and printing: every DK width and die-cut DK labels, black and red on DK-22251, 36 mm TZe tape, the **DYMO LabelWriter 550** family, the Brother PT-E550W and PT-P710BT, detection by IP address, a printer test kit, printer status in the print panel, a **redesigned tape label layout**, printing a ready-made label image, job priorities and pausing, chunked batches and queue limits |
| [1.11.0](https://github.com/strausmann/labelyard/milestone/11) | A **label designer** in the browser, e-mail and browser notifications, notices about new and security releases, API key details with refused calls, a device diagnostics page, monitoring through SNMP, a hardened image with a CVE scan, regular privacy checks, an in-browser demo on labelyard.app |

## Supported hardware

The printer protocols follow the [Brother PT-E550W/P750W/P710BT Raster Command Reference v1.02](https://download.brother.com/welcome/docp100064/cv_pte550wp750wp710bt_eng_raster_102.pdf) and the [QL-800/810W/820NWB Raster Command Reference](https://download.brother.com/welcome/docp100278/cv_ql800_eng_raster_101.pdf); page printers are reached over IPP (RFC 8011).

| Device | Kind | Tested |
|---|---|---|
| Brother PT-P750W | Tape printer (TZe) | Printing and status on the device |
| Brother PT-D600 | Tape printer (TZe), USB only, through the [USB network bridge](https://labelyard.app/install/printers/#usb-printers-through-a-bridge) | Tested with the hub by a contributor: printing, status, cart batches, high resolution and confirmed completion on the device |
| Brother QL-820NWB | Label printer (DK rolls) | Printing, status and confirmed completion on the device |
| Brother QL-1110NWB | Label printer (continuous DK rolls from 12 to 102 mm) | Not tested yet: driven like the QL-820NWB, a test on the device is pending ([#259](https://github.com/strausmann/labelyard/issues/259)) |
| HP LaserJet CP1525N | Page printer (IPP) | Status over IPP, sheet printing onto a started L4736REV sheet and the calibration check print on the device |

On the QL-1110NWB a label on 102 mm continuous tape runs across the roll by default, with the same three arrangements as on 62 mm, drawn larger:

<p align="center">
  <img src="docs/screenshots/ql102-across-compact.png" width="582" alt="A label on 102 mm tape, laid across the roll with the Compact arrangement: QR code on the left, asset tag, title and two detail lines beside it (rendered by the hub, not printed)">
</p>

Other Brother PT and QL models that share the command reference will likely work; other IPP printers should, since the hub uses only standard IPP operations. Tested another device, or one of these further? Please tell us with a [printer compatibility report](https://github.com/strausmann/labelyard/issues/new?template=printer-compatibility.yml) — works, partly works or not at all.

## Supported label sheets

The hub's catalog holds these sheet types; a fresh installation starts without any and adds them with one click in the sheet archive (**Catalog** tab). Avery Zweckform 3490, 6121, L4731REV and L4737REV are verified on real sheets. The measurements of the others come from the [gLabels templates](https://github.com/j-evins/glabels-qt) and are marked *unverified* until someone confirms them on a real sheet; please confirm or correct them with the [sheet type dimensions form](https://github.com/strausmann/labelyard/issues/new?template=sheet-type-feedback.yml) — the sheet archive in the hub opens it with the stored values filled in. Any other sheet can be added in the sheet archive (**New type**) or imported as JSON.

<details>
<summary>39 sheet types (A4 and US Letter)</summary>

| Vendor | Product codes | Labels | Label size | Per sheet | Page |
|---|---|---|---|---|---|
| Avery | 7160, L7160, J8160 | Mailing labels | 63.99 × 38.1 mm | 3 × 7 = 21 | A4 |
| Avery | 7162, L7162 | Mailing labels | 99.1 × 33.9 mm | 2 × 8 = 16 | A4 |
| Avery | 7164, L7164, J8164 | Address labels | 63.5 × 71.98 mm | 3 × 4 = 12 | A4 |
| Avery | 7165, L7165, J8165 | Address labels | 99.06 × 67.73 mm | 2 × 4 = 8 | A4 |
| Avery | 8651, L8651, J8651, J8551 (+2 more) | Mini address labels | 38.1 × 21.2 mm | 5 × 13 = 65 | A4 |
| Avery | L4732 | Mini labels | 35.6 × 16.9 mm | 5 × 16 = 80 | A4 |
| Avery Zweckform | 3474 | Address labels | 70 × 37 mm | 3 × 8 = 24 | A4 |
| Avery Zweckform | 3481 | Multipurpose labels | 70 × 41 mm | 3 × 7 = 21 | A4 |
| Avery Zweckform | 3490 | Universal labels, square cut | 70 × 36 mm | 3 × 8 = 24 | A4 |
| Avery Zweckform | 3669 | Rectangular labels | 70 × 50.8 mm | 3 × 5 = 15 | A4 |
| Avery Zweckform | 4760 | Lever arch file labels | 192 × 38 mm | 1 × 7 = 7 | A4 |
| Avery Zweckform | 4761 | Lever arch file labels | 192 × 61 mm | 1 × 4 = 4 | A4 |
| Avery Zweckform | 4780 | Multipurpose labels | 48.5 × 25.4 mm | 4 × 10 = 40 | A4 |
| Avery Zweckform | 6021 | Multipurpose labels | 46 × 16.9 mm | 4 × 16 = 64 | A4 |
| Avery Zweckform | 6121, 6121-65 | Universal labels | 38.1 × 21.18 mm | 5 × 13 = 65 | A4 |
| Avery Zweckform | L4731REV-25, L4731REV-10, L4731REV-65, L4731 | Mini labels, removable | 25.4 × 9.98 mm | 7 × 27 = 189 | A4 |
| Avery Zweckform | L4736REV-25, L4736REV-10, L4736REV-65, L4736REV-100 (+1 more) | Mini labels, removable | 45.7 × 21.2 mm | 4 × 12 = 48 | A4 |
| Avery Zweckform | L4737REV-25, L4737REV-10, L4737REV-100, L4737 | Universal labels, removable | 63.5 × 29.6 mm | 3 × 9 = 27 | A4 |
| Endisch | 6500040x | Round labels | 40 × 40 mm | 4 × 6 = 24 | A4 |
| Endisch | 6500060x | Round labels | 60 × 60 mm | 3 × 4 = 12 | A4 |
| Herma | 10001 | Rectangular labels | 25.4 × 10 mm | 7 × 27 = 189 | A4 |
| Herma | 4097, 4221, 4232, 4235 (+10 more) | Rectangular labels | 45.72 × 21.2 mm | 4 × 12 = 48 | A4 |
| Herma | 4098, 4222, 4233, 4347 (+12 more) | Rectangular labels | 63.5 × 29.6 mm | 3 × 9 = 27 | A4 |
| Herma | 4103, 4113, 4641b, 4677 (+14 more) | Rectangular labels | 63.5 × 38.1 mm | 3 × 7 = 21 | A4 |
| Herma | 4283, 5090, 5091 | Arch file labels | 192 × 39 mm | 1 × 6 = 6 | A4 |
| Herma | 4293, 5092 | Arch file labels | 192 × 38 mm | 1 × 7 = 7 | A4 |
| Herma | 4606, 4270 | Multipurpose labels | 38 × 21.2 mm | 5 × 13 = 65 | A4 |
| Herma | 4607, 4271 | Multipurpose labels | 48.3 × 16.9 mm | 4 × 16 = 64 | A4 |
| Herma | 4614, 4670, 5053 | Multipurpose labels | 66 × 33.8 mm | 3 × 8 = 24 | A4 |
| Herma | 4625, 4674, 5057 | Mailing labels | 105 × 42.3 mm | 2 × 7 = 14 | A4 |
| Avery | 5159 | Address labels | 101.6 × 38.1 mm | 2 × 7 = 14 | Letter |
| Avery | 5160, 5260, 5510, 5520 (+27 more) | Address labels | 66.67 × 25.4 mm | 3 × 10 = 30 | Letter |
| Avery | 5161, 5261, 5961, 8161 (+2 more) | Address labels | 101.6 × 25.4 mm | 2 × 10 = 20 | Letter |
| Avery | 5162, 5262, 5512, 5522 (+11 more) | Address labels | 101.6 × 33.87 mm | 2 × 7 = 14 | Letter |
| Avery | 5163, 5263, 5513, 5523 (+13 more) | Shipping labels | 101.6 × 50.8 mm | 2 × 5 = 10 | Letter |
| Avery | 5164, 5264, 5514, 5524 (+5 more) | Shipping labels | 101.6 × 84.67 mm | 2 × 3 = 6 | Letter |
| Avery | 5167, 5267, 5667, 5927 (+10 more) | Return address labels | 44.45 × 12.7 mm | 4 × 20 = 80 | Letter |
| Avery | 5195, 5295 | Round labels | 84.14 × 84.14 mm | 2 × 3 = 6 | Letter |
| Avery | 8195 | Return address labels | 44.45 × 16.92 mm | 4 × 15 = 60 | Letter |

</details>

## Tech Stack

**One container:** a single backend process serves the REST API, the live event stream and the web UI ([ADR 0047](docs/decisions/0047-single-process-deployment.md)). Printers are added in the UI (Settings > Printers), not through environment variables.

- **Backend** (`labelyard`, the only image): Python 3.12+, FastAPI, SQLModel (SQLite), asyncio
- **Printer protocols**: `nbuchwitz/ptouch` (PT-Series), `LunarEclipse363/brother_ql_next` (QL-Series, the maintained fork of `pklaus/brother_ql`), `pysnmp` for status polling; an own IPP client over `httpx` for page printers ([ADR 0050](docs/decisions/0050-ipp-page-printers-backend-kind.md)), with `reportlab` drawing the PDF pages
- **Web UI** (built into the backend image from `frontend/`): React + TypeScript, Vite, PWA (manifest + service worker + camera scanning) — [ADR 0048](docs/decisions/0048-react-typescript-web-ui.md)
- **Container**: Docker (multi-stage, one image), GHCR + Docker Hub publishing, multi-arch (amd64 + arm64)
- **CI/CD**: GitHub Actions, semantic-release, Dependabot

## Container images and tags

Every stable release publishes to **GitHub Container Registry (GHCR)** and **Docker Hub** with this tag scheme:

| Tag | Example for `1.0.0` | Use when |
|---|---|---|
| `1.0.0` | exact version | You want full reproducibility |
| `1.0` | latest patch in 1.0.x | Auto-update bug fixes |
| `1` | latest 1.x release | Stay on major version, get features |
| `latest` | most recent stable | You're fine with anything new |

Pre-releases (`1.0.0-rc.1` etc.) publish **only the full version tag** — never `latest`, `<major>`, or `<major>.<minor>` — so a pre-release can never silently become the default.

Both registries receive identical multi-arch images (`linux/amd64`, `linux/arm64`).

## Quick Start

The full guide is on the website: [getting started](https://labelyard.app/install/getting-started/), [Docker Compose](https://labelyard.app/install/) and [reverse proxies](https://labelyard.app/install/reverse-proxy/). The sample compose files (standalone / Traefik / Pangolin / Caddy) are in [`examples/`](examples/).

```bash
git clone https://github.com/strausmann/labelyard.git
cd labelyard/examples
cp .env.example .env
# Required: LABELYARD_SECRET_KEY (openssl rand -base64 32 | tr '+/' '-_')
#           LABELYARD_PUBLIC_URL (the address you open the hub at; a local
#           address such as http://localhost:8000 is fine)
$EDITOR .env
docker compose -f compose.standalone.yml up -d

curl http://localhost:8000/healthz
curl http://localhost:8000/api/v1/info
# Open http://localhost:8000/ and sign in. A fresh install has no admin key:
# either set LABELYARD_BOOTSTRAP_ADMIN_KEY (one-time key, 32+ characters) or run
docker exec labelyard labelyard admin create-key --scope admin --name first-admin
# then add your printers under Settings > Printers.
```

Other containers in the same stack can call the hub directly with an API key: [calling Labelyard from another container](https://labelyard.app/integrations/#calling-labelyard-from-another-container).

For the REST API alone, without the web UI, see [`examples/compose.backend-only.yml`](examples/compose.backend-only.yml).

## REST API surface

The complete, always current reference is served by the hub itself at `/docs` (interactive) and `/openapi.json`. The calls most integrations need:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/print` | Submit a print job (body below) |
| `GET` | `/api/v1/jobs/{job_id}` | Poll job status |
| `GET` | `/healthz` | Liveness probe |
| `GET` | `/readiness` | Readiness probe |

### Health Probes

The backend exposes two HTTP probes with different semantics:

| Endpoint | Purpose | What it answers |
|----------|---------|-----------------|
| `GET /healthz` | Liveness — Docker / Kubernetes container restart signal | "the process and the event loop are alive" |
| `GET /readiness` | Readiness — reverse-proxy routing signal | "the process can serve traffic right now": database connectable, alembic at head, templates seeded, runtime printer matches DB, SNMP probe fresh, queue worker alive, SSE bus capacity ok |

`/readiness` returns HTTP 200 with `status` of `ready` (all checks ok) or `degraded` (non-critical checks failing — still routable), and HTTP 503 with `not-ready` when a critical check (database, alembic, template_seed) fails.

The check `render_slots` counts page renders (sheet previews, page jobs) that ran past `LABELYARD_RENDER_TIMEOUT_S` (default 60 s) and whose drawing thread has not ended (`metric.stuck` of `metric.slots`). A thread cannot be stopped, so such a render keeps its slot until it ends; with every slot stuck the check fails and the hub reports `degraded`. `/healthz` does not look at it, so the container healthcheck never restarts the hub for it: restart the hub by hand.

Pangolin's `targets[0].healthcheck.path` can use `/readiness` for deep checks instead of `/healthz`; Docker container healthchecks should stay on `/healthz` to avoid restart loops on transient DB failures.

### `POST /api/v1/print` request body

```jsonc
{
  // One of the ContentType values (app/schemas/content_type.py), e.g. "qr_two_lines".
  "content_type": "qr_two_lines",
  // Exactly one of `data` or `lookup` is required.
  "data":    { "title": "Asset 123",
               "primary_id": "ASSET-123",
               "qr_payload": "https://snipe.example/assets/123",
               "secondary": ["optional", "extra lines"] },
  // "lookup": { "app": "snipeit", "identifier": "123" },
  "options": { "copies": 1,              // 1..10, default 1
               "auto_cut": true,
               "high_resolution": false }
}
```

Unknown fields are rejected (`extra="forbid"`). The label is laid out for the loaded tape width.

### Synchronous error codes (`POST /api/v1/print`)

| HTTP | `error_code` | When |
|---|---|---|
| 409 | `tape_empty` | preflight detects no media |
| 409 | `no_tape_loaded` | no tape cassette is loaded |
| 409 | `printer_cover_open` | preflight detects cover open |
| 409 | `printer_disabled` | the printer is disabled |
| 409 | `unsupported_tape` | the loaded tape width is not supported by the layout engine |
| 422 | `content_type_data_mismatch` | `data` lacks fields the `content_type` needs (`error_detail.missing_fields`) |
| 422 | `integration_unknown_app` | `lookup.app` is not a configured integration |
| 502 | `integration_lookup_failed` | integration plugin raised |
| 503 | `printer_offline` | SNMP preflight could not reach the printer |

## Environment variables

Two variables are required: `LABELYARD_SECRET_KEY` (master key for the secrets stored in the database; `openssl rand -base64 32 | tr '+/' '-_'`) and `LABELYARD_PUBLIC_URL` (the address people open the hub at; a local one such as `http://localhost:8000` is fine). Every other variable, its default and what it does: [configuration reference](https://labelyard.app/reference/configuration/). Printers have no variables: they are managed in Settings > Printers.

## Documentation

**On the website <https://labelyard.app> (user and developer docs, built from [`website/`](website/)) and in this repository:**

- [Architecture overview](https://labelyard.app/developers/architecture/) — how the pieces fit
- [Decisions (ADRs)](docs/decisions/) — *why* each architectural choice was made
- [Getting started](https://labelyard.app/install/getting-started/) — from `docker compose up` to the first label, the phone app and webhooks
- [Plugin authoring](https://labelyard.app/developers/plugin-authoring/) — adding a printer model or a lookup plugin
- [Privacy policy](docs/policies/privacy.md), [Trademark policy](docs/policies/trademarks.md)
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — Conventional Commits, TDD, PR workflow

**On the wiki (tutorials and platform recipes — community-friendly):**

- [Snipe-IT integration](https://github.com/strausmann/labelyard/wiki/Snipe-IT-Integration)
- [Grocy integration](https://github.com/strausmann/labelyard/wiki/Grocy-Integration)
- [Spoolman integration](https://github.com/strausmann/labelyard/wiki/Spoolman-Integration)

**Live API reference** (when running): `/openapi.json` and `/docs` (interactive reference, Scalar, served by the hub itself) — see [ADR 0045](docs/decisions/0045-openapi-contract-scalar-docs-generated-ui-types.md).

## Contributing

Contributions are welcome — especially **printer model plugins**. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow (Conventional Commits, TDD, semantic-release).

## Trademarks and disclaimer

> **Brother**, **P-touch**, **PT-Series**, and **QL-Series** are trademarks or registered trademarks of **Brother Industries, Ltd.** All other trademarks are the property of their respective owners.
>
> This project is **not affiliated with, endorsed by, or sponsored by Brother Industries, Ltd.** It is an independent open-source project that interoperates with Brother label printers via documented protocols (Brother Raster Command Reference, IEEE 802.3, RFC 3805 SNMP Printer-MIB, RFC 8011 IPP).
>
> "Brother" is used in this README solely for the purpose of describing the hardware that this software is compatible with. No commercial use of the Brother trademarks is intended.

## License

Labelyard is licensed under the **GNU Affero General Public License, version 3 or later** (`AGPL-3.0-or-later`) — see [LICENSE](LICENSE).

Releases up to and including 1.0.3 are MIT; from 1.1.0 on AGPL-3.0-or-later. Anyone who received an earlier release keeps the MIT terms for that release.

Why the change:

- The hub depends on [`brother_ql_next`](https://github.com/LunarEclipse363/brother_ql_next), which is GPL-3.0-only, so the combined work is distributed under terms at least as strong as GPL-3.0.
- The hub is a network service. Section 13 of the AGPL gives the people who use a modified version over a network the right to its source.

If you run a modified version for others, set `HUB_REPO_URL` to where its source is published — the About page links there. Unmodified releases link to the exact tag of the running version.

## Supply chain: SBOM and provenance

The container images carry a software bill of materials and a build provenance attestation in the registry, and the About page lists the licences of the third-party packages of the web app and the Python backend. The image index is signed with cosign. How to read the attestations without pulling the image, how to verify the signature, what the web bundle's CycloneDX document (`frontend.cdx.json`) covers and the policy behind the lists: [docs/supply-chain.md](docs/supply-chain.md).

## Acknowledgements

- [`LunarEclipse363/brother_ql_next`](https://github.com/LunarEclipse363/brother_ql_next) — QL-Series Python library (fork of [`pklaus/brother_ql`](https://github.com/pklaus/brother_ql))
- [`nbuchwitz/ptouch`](https://github.com/nbuchwitz/ptouch) — PT-Series Python library
- [`donkie/Spoolman`](https://github.com/donkie/Spoolman), [Grocy](https://github.com/grocy/grocy), [Snipe-IT](https://github.com/snipe/snipe-it) — apps this hub integrates with
