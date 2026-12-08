// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import { useLingui as useMacroLingui } from "@lingui/react/macro";
import type { ContentType, LookupApp } from "./cart";

export const LOOKUP_APPS: readonly LookupApp[] = ["snipeit", "grocy", "spoolman"];
export const isLookupApp = (value: string): value is LookupApp => (LOOKUP_APPS as readonly string[]).includes(value);

/** The same mapping as the QR landing paths in `backend/app/api/routes/qr.py`. */
export const QR_PATH_APP = { loc: "snipeit", asset: "snipeit", spool: "spoolman", product: "grocy" } as const satisfies Record<string, LookupApp>;

/** Layouts a looked-up item can be printed with (a label needs a title, a code and a link). */
export const LOOKUP_CONTENT_TYPES: readonly ContentType[] = [
  "qr_two_lines",
  "qr_one_line",
  "qr_three_lines",
  "qr_only",
  "text_two_lines",
  "text_one_line",
];
export const DEFAULT_CONTENT_TYPE: ContentType = "qr_two_lines";

/**
 * The spool labels: Classic (QR code left, #493), Tower (QR code on top, #493), Swatch (the colour swatch of #346, #503),
 * Line and Two lines for P-touch tape below 12 mm (#503) and Basic, the spool without spool data (#503).
 */
export const SPOOL_CLASSIC: ContentType = "spool_classic";
export const SPOOL_TOWER: ContentType = "spool_tower";
export const SPOOL_SWATCH: ContentType = "spool_swatch";
export const SPOOL_LINE: ContentType = "spool_line";
export const SPOOL_TWO_LINES: ContentType = "spool_two_lines";
export const SPOOL_BASIC: ContentType = "spool_basic";

const SPOOL_LABELS: readonly string[] = [SPOOL_CLASSIC, SPOOL_TOWER, SPOOL_SWATCH, SPOOL_LINE, SPOOL_TWO_LINES, SPOOL_BASIC];

/** Whether `type` is one of the spool label values. */
export const isSpoolLabel = (type: string): boolean => SPOOL_LABELS.includes(type);

/** What the spool label offer depends on: the chosen printer and the tape in it. */
export interface MediumContext {
  /** The chosen printer's backend (`brother_ql`, `ptouch`, `ipp` for a sheet printer), if one is chosen. */
  backend?: string | null;
  /** The loaded tape width in mm. */
  tapeMm?: number;
  /** The lookup returned spool data (`extra.swatch`); unknown (not given) counts as yes. Without it only Basic is offered. */
  hasSwatch?: boolean;
}

/** QL DK widths that carry Classic and Swatch (backend `SPOOL_QL_DOTS`, `SWATCH_TAPES`); Tower only on 62 and 102 mm. */
const QL_CLASSIC_MM: readonly number[] = [29, 38, 50, 54, 62, 102];
const QL_TOWER_MM: readonly number[] = [62, 102];
const PTOUCH_TAPE_MM: readonly number[] = [4, 6, 9, 12, 18, 24];
/** P-touch widths of the narrow layouts (backend `NARROW_TAPES_MM`); 4 is the 3.5 mm tape. */
const PTOUCH_LINE_MM: readonly number[] = [4, 6, 9];
const PTOUCH_TWO_LINES_MM: readonly number[] = [9];

/** Whether the printer and tape in `ctx` carry `type` (backend `offers_spool_label`); unknown means yes. */
export function spoolLabelOffered(type: ContentType, ctx?: MediumContext): boolean {
  if (!isSpoolLabel(type)) return true;
  if (type === SPOOL_BASIC) return true; // every medium has a layout for the spool without spool data
  const unknown = ctx?.backend === undefined || ctx.backend === null;
  const narrow = type === SPOOL_LINE || type === SPOOL_TWO_LINES;
  if (unknown) return !narrow; // the narrow layouts need a P-touch printer to be named
  if (ctx.backend === "ipp") return !narrow; // sheets: all three wide layouts, no tape layout
  const tapeMm = ctx.tapeMm;
  if (tapeMm === undefined) return ctx.backend === "ptouch" || !narrow; // a P-touch with an unknown tape may carry any of them
  if (ctx.backend === "brother_ql") return !narrow && (type === SPOOL_TOWER ? QL_TOWER_MM : QL_CLASSIC_MM).includes(tapeMm);
  // P-touch: Classic from 12 mm, Tower from 18 mm, Line on 3.5, 6 and 9 mm, Two lines on 9 mm; no Swatch
  if (type === SPOOL_SWATCH) return false;
  if (type === SPOOL_LINE) return PTOUCH_LINE_MM.includes(tapeMm);
  if (type === SPOOL_TWO_LINES) return PTOUCH_TWO_LINES_MM.includes(tapeMm);
  return PTOUCH_TAPE_MM.includes(tapeMm) && tapeMm >= (type === SPOOL_CLASSIC ? 12 : 18);
}

/**
 * The layouts an item of `app` offers, in the order the choice lists them. A Spoolman spool offers the spool layouts its
 * medium carries and no generic template (#503): Classic, Tower and Swatch, on P-touch tape below 12 mm Line (and Two
 * lines on 9 mm). A spool without spool data offers Basic only. The list is never empty: a medium none of them fits
 * gets Basic.
 */
export const contentTypesFor = (app: LookupApp, ctx?: MediumContext): readonly ContentType[] => {
  if (app !== "spoolman") return LOOKUP_CONTENT_TYPES;
  if (ctx?.hasSwatch === false) return [SPOOL_BASIC];
  const offered = [SPOOL_CLASSIC, SPOOL_TOWER, SPOOL_SWATCH, SPOOL_LINE, SPOOL_TWO_LINES].filter((type) => spoolLabelOffered(type, ctx));
  return offered.length > 0 ? offered : [SPOOL_BASIC];
};

/**
 * The layouts of one cart line (#503). The cart does not know whether Spoolman has spool data for the spool, so a spool
 * can always switch to the layout without spool data; the medium of the chosen printer narrows the rest, and the line's
 * own layout is always among them, so the choice shows what preview and print use.
 */
export const cartContentTypesFor = (app: LookupApp, current: ContentType, ctx?: MediumContext): readonly ContentType[] => {
  const offered = contentTypesFor(app, ctx);
  const withBasic = app === "spoolman" && !offered.includes(SPOOL_BASIC) ? [...offered, SPOOL_BASIC] : offered;
  return withBasic.includes(current) ? withBasic : [current, ...withBasic];
};

/**
 * The layout an item starts with (#346, #493, #503): the first the choice offers. A Spoolman spool never starts on a
 * generic template: with nothing known (the quick add from the recent list) that is Classic, on a narrow P-touch tape
 * Line, without spool data Basic. Other apps start on the default.
 */
export const defaultContentTypeFor = (app: LookupApp, ctx?: MediumContext): ContentType =>
  app === "spoolman" ? contentTypesFor(app, ctx)[0]! : DEFAULT_CONTENT_TYPE;

/** A cart line as stored: a Spoolman spool with a generic template (stored before #503) is a Classic line. */
export const spoolLineContentType = (app: LookupApp, type: ContentType): ContentType => (app === "spoolman" && !isSpoolLabel(type) ? SPOOL_CLASSIC : type);

const APP_NAMES = { snipeit: msg`Snipe-IT`, grocy: msg`Grocy`, spoolman: msg`Spoolman` };

/** For code outside React (search sources); components use `useAppName`. */
export const appNameOf = (app: LookupApp): string => i18n._(APP_NAMES[app]);

export function useAppName(): (app: LookupApp) => string {
  const { _ } = useLingui();
  return (app) => _(APP_NAMES[app]);
}

export function useContentTypeLabel(): (type: ContentType) => string {
  const { t } = useMacroLingui();
  return (type) => {
    switch (type) {
      case "qr_two_lines":
        return t`QR code, code and title`;
      case "qr_one_line":
        return t`QR code and code`;
      case "qr_three_lines":
        return t`QR code, code, title and detail`;
      case "qr_only":
        return t`QR code only`;
      case "text_two_lines":
        return t`Code and title, no QR code`;
      case "text_one_line":
        return t`Code only, no QR code`;
      case "spool_classic":
        return t`Spool label, QR code left`;
      case "spool_tower":
        return t`Spool label, QR code on top`;
      case "spool_swatch":
        return t`Spool label, swatch`;
      case "spool_line":
        return t`Spool label, one line`;
      case "spool_two_lines":
        return t`Spool label, two lines`;
      case "spool_basic":
        return t`Spool label, ID and name`;
      case "qr_with_listing":
        return t`QR code and a list`;
      default:
        return type;
    }
  };
}

/** Only web links become links: the URL comes from another system. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

/** `12mm laminated …` -> 12; the preview needs a tape width and 12 is the common one. */
export function tapeMmOf(tapeLoaded: string | null | undefined): number {
  const match = /^\s*(\d+)\s*mm/i.exec(tapeLoaded ?? "");
  return match ? Number(match[1]) : 12;
}
