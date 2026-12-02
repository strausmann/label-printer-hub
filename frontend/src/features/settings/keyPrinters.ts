// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Which printers a key may print on: every printer, or only the listed ones (`allowed_printer_ids`, #283). */
export interface Restriction {
  mode: "all" | "only";
  ids: string[];
}

/** The stored list as a choice: an empty list means every printer. */
export const restrictionOf = (allowed: readonly string[]): Restriction =>
  allowed.length === 0 ? { mode: "all", ids: [] } : { mode: "only", ids: [...allowed] };

/**
 * The body of `POST /api/v1/admin/api-keys`. A printer list goes along only for a key limited to printers and never
 * with the admin scope: an admin key acts on every printer, and the hub refuses the list (422).
 */
export function createBody(name: string, scopes: string[], restriction: Restriction): { name: string; scopes: string[]; allowed_printer_ids?: string[] } {
  if (restriction.mode === "all" || scopes.includes("admin")) return { name, scopes };
  return { name, scopes, allowed_printer_ids: restriction.ids };
}

/** The printers of a list by name, in the list's order; an id no printer has any more reads as `unknown`. */
export function printerNames(ids: readonly string[], printers: readonly { id: string; name: string }[] | undefined, unknown: string): string {
  if (!printers) return ids.join(", ");
  return ids.map((id) => printers.find((p) => p.id === id)?.name ?? unknown).join(", ");
}

/**
 * The choice without the ids of printers that no longer exist. The tick list shows only existing printers, so an id of a
 * deleted one would stay hidden, be saved again and hide the "tick at least one printer" warning. While the printers are
 * not known yet the choice is returned as it is.
 */
export function onlyKnownPrinters(restriction: Restriction, printers: readonly { id: string }[] | undefined): Restriction {
  if (!printers) return restriction;
  return { ...restriction, ids: restriction.ids.filter((id) => printers.some((p) => p.id === id)) };
}
