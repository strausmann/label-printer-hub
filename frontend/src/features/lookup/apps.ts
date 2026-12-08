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

/** The three spool labels: Classic (QR code left, #493), Tower (QR code on top, #493) and Swatch (the colour swatch of #346, #503). */
export const SPOOL_CLASSIC: ContentType = "spool_classic";
export const SPOOL_TOWER: ContentType = "spool_tower";
export const SPOOL_SWATCH: ContentType = "spool_swatch";

/** Whether `type` is one of the three spool label values. */
export const isSpoolLabel = (type: string): boolean => type === SPOOL_SWATCH || type === SPOOL_CLASSIC || type === SPOOL_TOWER;

/** What the spool label offer depends on: the chosen printer and the tape in it. */
export interface MediumContext {
  /** The chosen printer's backend (`brother_ql`, `ptouch`, `ipp` for a sheet printer), if one is chosen. */
  backend?: string | null;
  /** The loaded tape width in mm. */
  tapeMm?: number;
}

/** QL DK widths that carry Classic and Swatch (backend `SPOOL_QL_DOTS`, `SWATCH_TAPES`); Tower only on 62 and 102 mm. */
const QL_CLASSIC_MM: readonly number[] = [29, 38, 50, 54, 62, 102];
const QL_TOWER_MM: readonly number[] = [62, 102];
const PTOUCH_TAPE_MM: readonly number[] = [4, 6, 9, 12, 18, 24];

/** Whether the printer and tape in `ctx` carry `type` (backend `offers_spool_label`); unknown means yes. */
export function spoolLabelOffered(type: ContentType, ctx?: MediumContext): boolean {
  if (!isSpoolLabel(type)) return true;
  if (ctx?.backend === undefined || ctx.backend === null || ctx.backend === "ipp") return true; // sheets and unknown: all three
  const tapeMm = ctx.tapeMm;
  if (tapeMm === undefined) return true;
  if (ctx.backend === "brother_ql") return (type === SPOOL_TOWER ? QL_TOWER_MM : QL_CLASSIC_MM).includes(tapeMm);
  // P-touch: Classic from 12 mm, Tower from 18 mm, no Swatch; a width no TZe tape has offers none
  if (type === SPOOL_SWATCH) return false;
  return PTOUCH_TAPE_MM.includes(tapeMm) && tapeMm >= (type === SPOOL_CLASSIC ? 12 : 18);
}

/**
 * The layouts an item of `app` offers, in the order the choice lists them. A Spoolman item offers Classic, Tower and
 * Swatch where the medium carries them and no generic template (#503); the list is empty on a medium that carries none.
 */
export const contentTypesFor = (app: LookupApp, ctx?: MediumContext): readonly ContentType[] =>
  app === "spoolman" ? [SPOOL_CLASSIC, SPOOL_TOWER, SPOOL_SWATCH].filter((type) => spoolLabelOffered(type, ctx)) : LOOKUP_CONTENT_TYPES;

/**
 * The layout an item starts with (#346, #493, #503). A Spoolman spool starts on Classic, with or without a printer,
 * a tape or swatch data: it never starts on a generic template, which it does not offer. Other apps start on the
 * default. On a tape that does not carry Classic the preview says so (409 `unsupported_tape`).
 */
export const defaultContentTypeFor = (app: LookupApp): ContentType => (app === "spoolman" ? SPOOL_CLASSIC : DEFAULT_CONTENT_TYPE);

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
