// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { components } from "../../api/schema.gen";
import { AssetIcon, ClockIcon, InfoIcon, PencilIcon, ProductIcon, QrCodeIcon, QuestionIcon, SpoolIcon } from "../../shell/icons";
import type { ContentType } from "../lookup/cart";
import { isLookupApp, isSpoolLabel } from "../lookup/apps";
import type { CellContent } from "./SheetGrid";
import { isCartLine, type PrintLine, type RawLabelData } from "./print/plan";

type CellRead = components["schemas"]["CellRead"];
type CellLabel = components["schemas"]["CellLabel"];

/**
 * What the hub can say about a cell that is not free (#248): it has a stored label, it was printed before labels were
 * stored ("not recorded"), it was marked by hand, or it holds the sheet's own code. Told by the flags the hub sets,
 * never guessed from `source`.
 */
export type CellKind = "recorded" | "not-recorded" | "hand" | "sheet-code";

export function cellKind(cell: CellRead): CellKind {
  if (cell.is_id_cell) return "sheet-code";
  if (cell.marked_by_hand) return "hand";
  return cell.summary ? "recorded" : "not-recorded";
}

/**
 * The two lines a recorded cell shows: the ref (else the first line), then the first line when it says something
 * else, else the purpose. Empty strings are left out.
 */
export function cellLines(cell: CellRead): string[] {
  const first = cell.summary?.first_line.trim() ?? "";
  const ref = cell.ref?.trim() ?? "";
  const top = ref || first;
  const purpose = cell.purpose?.trim() ?? "";
  const next = first && first !== top ? first : purpose && purpose !== top ? purpose : "";
  return [top, next].filter((line) => line !== "");
}

const APP_ICON = { snipeit: AssetIcon, grocy: ProductIcon, spoolman: SpoolIcon } as const;

/** The icon of the integration a cell's label came from; a label from any other client gets the tag. */
export function sourceIcon(source: string): { key: string; icon: React.JSX.Element } {
  const Icon = isLookupApp(source) ? APP_ICON[source] : AssetIcon;
  return { key: isLookupApp(source) ? source : "label", icon: <Icon /> };
}

/** What each cell shows in the sheet view: icon and text from the sheet answer alone, no render (#248, M13). */
export function useCellContent(): (cell: CellRead | undefined) => CellContent | null {
  const { t } = useLingui();
  return (cell) => {
    if (!cell) return null;
    const kind = cellKind(cell);
    if (kind === "sheet-code") return { icon: <QrCodeIcon />, iconKey: "sheet-code", lines: [t({ message: "Sheet code", context: "cell content" })] };
    if (kind === "hand") return { icon: <PencilIcon />, iconKey: "hand", lines: [t({ message: "Marked by hand", context: "cell content" })], muted: true };
    const lines = kind === "recorded" ? cellLines(cell) : [];
    if (cell.state === "reserved") return { icon: <ClockIcon />, iconKey: "printing", lines: [t({ message: "Printing…", context: "cell content" }), ...lines.slice(0, 1)], muted: true };
    if (cell.state === "unconfirmed") return { icon: <QuestionIcon />, iconKey: "unconfirmed", lines: [t({ message: "Unconfirmed", context: "cell content" }), ...lines.slice(0, 1)] };
    if (kind === "not-recorded") return { icon: <InfoIcon />, iconKey: "not-recorded", lines: [t({ message: "Not recorded", context: "cell content" })], muted: true };
    const { key, icon } = sourceIcon(cell.source);
    return { icon, iconKey: key, lines, code: !!cell.ref?.trim() };
  };
}

const RAW_FIELDS = ["title", "primary_id", "qr_payload", "secondary", "items", "swatch"] as const;

/** The stored label data as a raw sheet item takes it: the known fields only, nothing empty. */
function rawData(data: Record<string, unknown>): RawLabelData {
  const raw: Record<string, unknown> = {};
  for (const field of RAW_FIELDS) {
    const value = data[field];
    if (value === null || value === undefined) continue;
    if (Array.isArray(value) && value.length === 0) continue;
    raw[field] = value;
  }
  return raw as RawLabelData;
}

/**
 * The line "Print again" opens the print dialog with (#248). An integration item is looked up again by its source
 * and ref, like any other print of it. Any other label goes out as the raw data it was printed from, listing rows
 * and spool swatch included. The content type is the one asked for, so the hub maps it for the target sheet again.
 */
export function printLineOf(label: CellLabel, cell: number): PrintLine {
  const requested = label.layout.requested_content_type;
  const asked = (typeof requested === "string" && requested !== "" ? requested : label.content_type) as ContentType;
  const data = label.label_data;
  const text = (value: unknown) => (typeof value === "string" && value.trim() !== "" ? value : null);
  const name = text(label.purpose) ?? text(data.title) ?? text(data.primary_id) ?? label.ref ?? `#${cell}`;
  // A label Grocy sent itself (#281) carries its Grocycode as ref (`grcy:p:12`), not an item id: it is printed from
  // what was stored, like any raw label.
  const grocycode = label.source === "grocy" && !!label.ref?.startsWith("grcy:");
  if (isLookupApp(label.source) && label.ref && !grocycode) {
    return { app: label.source, id: label.ref, name, content_type: asked, copies: 1 };
  }
  const raw = rawData(data);
  // A label the sheet type drew without a code has none to send: asking for the QR layout again would leave the hub a
  // QR layout with no payload (refused on any sheet type that allows codes). It is printed again as it was drawn.
  const contentType = drawsQr(asked) && !raw.qr_payload && !drawsQr(label.content_type) ? (label.content_type as ContentType) : asked;
  return { raw, source: label.source, ref: label.ref, purpose: label.purpose, id: `cell-${cell}`, name, content_type: contentType, copies: 1 };
}

/**
 * Whether a content type draws a QR code: every `qr_*` type and the spool label, the types whose required fields
 * include `qr_payload` in the server's `REQUIRED_FIELDS` (`services/layout_engine.py`).
 */
export const drawsQr = (contentType: string): boolean => contentType.startsWith("qr_") || isSpoolLabel(contentType);

/**
 * A raw label whose code the hub withholds from this key (19a: for a key that is not an admin, a code naming an
 * internal address is `null`). It is told by the label as it was DRAWN: a label the sheet type mapped to a layout
 * without a code never needed one, and printed again onto the same type it is mapped the same way. A drawn QR code
 * whose payload came back empty cannot be printed again, so the panel says so instead of offering a print the hub
 * would refuse. Integration items are looked up again and are never affected.
 */
export function codeWithheld(label: CellLabel, line: PrintLine): boolean {
  return !isCartLine(line) && drawsQr(label.content_type) && !line.raw.qr_payload;
}
