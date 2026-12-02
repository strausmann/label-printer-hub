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
