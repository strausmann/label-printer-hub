// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { watchBatch } from "../jobs/printWatch";
import { useDebounced, type LayoutOptions } from "../layout/ql";
import { isSpoolLabel } from "./apps";
import { submitBatch, type CartItem, type ContentType, type LookupApp } from "./cart";

export type LookupResult = components["schemas"]["LookupResult"];

/** A data URL has no lifetime to manage (an object URL would need revoking at the right moment). */
export async function toDataUrl(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:${blob.type || "image/png"};base64,${btoa(binary)}`;
}

export const PREVIEW_DEBOUNCE_MS = 200;

export const lookupKey = (app: string, id: string) => ["lookup", app, id] as const;

export const useLookup = (app: LookupApp, id: string) =>
  useQuery({
    queryKey: lookupKey(app, id),
    queryFn: () => apiFetch<LookupResult>(`/api/v1/lookup/${app}/${encodeURIComponent(id)}`),
    retry: false,
  });

/** The spool label's data from a Spoolman lookup (`extra.swatch`), sent back as `data.swatch`; else undefined. */
export const swatchOf = (item: LookupResult): unknown | undefined => {
  const swatch = item.extra?.swatch;
  return swatch && typeof swatch === "object" ? swatch : undefined;
};

const secondaryOf = (item: LookupResult): string[] => {
  const s = item.extra?.secondary;
  return Array.isArray(s) ? s.filter((x): x is string => typeof x === "string") : [];
};

/**
 * The label as a PNG, drawn from what the lookup returned. The print itself looks the item
 * up again on the server, so the preview is a close picture, not a promise.
 */
export function usePreviewImage(item: LookupResult, contentType: ContentType, tapeMm: number, enabled = true, layout?: LayoutOptions) {
  // A run of clicks on the layout choice asks for one preview, not one per click.
  // The spool label is one fixed across image: no orientation or preset ever travels with it (#346).
  const wanted = JSON.stringify(isSpoolLabel(contentType) ? null : (layout ?? null));
  const settled = useDebounced(wanted, PREVIEW_DEBOUNCE_MS);
  const asked = JSON.parse(settled) as LayoutOptions | null;
  const swatch = swatchOf(item);
  const query = useQuery({
    queryKey: ["preview", item.app, item.id, item.name, contentType, tapeMm, settled, JSON.stringify(swatch ?? null)],
    queryFn: () =>
      apiFetch<Blob>("/api/v1/render/preview", {
        method: "POST",
        as: "blob",
        json: {
          content_type: contentType,
          tape_mm: tapeMm,
          ...asked,
          data: {
            title: item.name,
            primary_id: item.id,
            secondary: secondaryOf(item),
            ...(isSpoolLabel(contentType) && swatch !== undefined ? { swatch } : {}),
          },
          // #247: the hub looks the item up and draws the code a print of it carries; `item.url`
          // is only the public link and is null without a web address.
          item: { app: item.app, id: item.id },
        },
      }).then(toDataUrl),
    retry: false,
    staleTime: 60_000,
    // Not while the choice is still moving (the debounce has not caught up): that request would be a wrong one.
    enabled: enabled && settled === wanted,
    // The old picture stays (dimmed) while the new one is drawn, so the preview does not flash empty.
    placeholderData: keepPreviousData,
  });
  return {
    url: query.data ?? null,
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    /** A picture of an earlier choice is shown while the current one is drawn. */
    isRefreshing: query.isPlaceholderData || settled !== wanted,
  };
}

/** Print one item now: a batch of one. */
export function usePrintNow() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ printerKey, item, layout }: { printerKey: string; item: CartItem; layout?: LayoutOptions }) =>
      submitBatch(printerKey, [item], layout),
    onSuccess: (accepted) => void watchBatch("item", accepted),
    onSettled: () => void client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}
