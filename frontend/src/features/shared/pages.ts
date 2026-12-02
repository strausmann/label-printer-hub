// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The pages of a list paged by offset, as one list. Each page is its own snapshot: an entry added on top between two
 * requests pushes the last entry of one page onto the next, and it would show twice. The first answer for an id wins
 * (the earlier page is the newer view of it), as `uniqueByCode` does for the sheet list.
 */
export function uniqueEntries<T extends { id: string }>(pages: readonly (readonly T[])[] | undefined): T[] {
  const seen = new Set<string>();
  return (pages ?? []).flat().filter((entry) => !seen.has(entry.id) && (seen.add(entry.id), true));
}
