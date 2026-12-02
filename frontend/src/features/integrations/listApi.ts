// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import { queryString } from "../../api/queryString";
import type { components } from "../../api/schema.gen";
import type { LookupApp } from "../lookup/cart";

export type LookupPage = components["schemas"]["LookupPage"];
export type LookupHit = components["schemas"]["LookupHit"];

/** Items one "Show more" adds. */
export const LIST_PAGE_SIZE = 50;

export const itemListKey = (app: LookupApp, query: string) => ["lookup-list", app, query] as const;

/**
 * An integration's items, newest first, matching `query` (all of them when blank), a page at a time (#242, #383).
 * While a new query loads, the previous list stays, so the rows do not flash empty on every keystroke.
 */
export const useItemList = (app: LookupApp, query: string) =>
  useInfiniteQuery({
    queryKey: itemListKey(app, query),
    initialPageParam: 1,
    // The signal ends a search a newer one has replaced; the hub's scan of the integration is not asked for again.
    queryFn: ({ pageParam, signal }) =>
      apiFetch<LookupPage>(`/api/v1/lookup/${app}${queryString({ q: query.trim(), page: pageParam, page_size: LIST_PAGE_SIZE })}`, { signal }),
    getNextPageParam: (last) => (last.page * last.page_size < last.total ? last.page + 1 : undefined),
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 30_000,
    // A refetch asks for every page loaded so far; coming back to the tab is no reason for that.
    refetchOnWindowFocus: false,
  });

/** The items of all loaded pages, each id once (the first one wins): the list can move between two pages. */
export function distinctItems(pages: readonly LookupPage[]): LookupHit[] {
  const seen = new Set<string>();
  return pages.flatMap((p) => p.items).filter((item) => !seen.has(item.id) && !!seen.add(item.id));
}

/** A filament colour as a CSS colour; anything that is not `RRGGBB` is dropped (it comes from another system). */
export const cssColour = (hex: string): string | null => (/^[0-9a-f]{6}$/i.test(hex) ? `#${hex}` : null);

/** The swatch background: one colour, or hard stripes for a multi-colour filament. */
export function swatchBackground(colours: readonly string[]): string | null {
  const css = colours.map(cssColour).filter((c): c is string => c !== null);
  if (css.length === 0) return null;
  if (css.length === 1) return css[0]!;
  const step = 100 / css.length;
  const stops = css.map((c, i) => `${c} ${(i * step).toFixed(2)}% ${((i + 1) * step).toFixed(2)}%`);
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

/** Ids in the order their labels come out: numbers ascending (spool 41 before 42), others as text. */
export const byLabelOrder = (a: string, b: string) => a.localeCompare(b, undefined, { numeric: true });
