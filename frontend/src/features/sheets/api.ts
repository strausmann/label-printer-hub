// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, apiFetchWithHeaders, fetchAllPages, nextLink } from "../../api/client";
import { queuedJobs } from "../../api/errorDetail";
import { queryString } from "../../api/queryString";
import type { components } from "../../api/schema.gen";
import { watchPrint } from "../jobs/printWatch";
import { statusKey } from "../printers/api";
import { toDataUrl } from "../lookup/api";
import {
  capabilitiesKey,
  cellLabelKey,
  cellPreviewKey,
  marginCheckKey,
  nextCodeKey,
  SHEET_PREVIEW_KEY,
  sheetKey,
  sheetPreviewKey,
  sheetsKey,
  sheetsListKey,
  typesListKey,
  type SheetPrintRequest,
} from "./keys";

export {
  calibrationKey,
  capabilitiesKey,
  sheetKey,
  sheetPreviewKey,
  sheetsKey,
  sheetsListKey,
  typeKey,
  typesKey,
  typesListKey,
} from "./keys";
export type { SheetPrintRequest } from "./keys";

type Schemas = components["schemas"];
export type SheetRead = Schemas["SheetRead"];
export type SheetSummary = Schemas["SheetSummary"];
export type SheetCreate = Schemas["SheetCreate"];
export type SheetCreated = Schemas["SheetCreated"];
export type SheetPreview = Schemas["SheetPreview"];
export type SheetPrintResponse = Schemas["SheetPrintResponse"];
export type NextCode = Schemas["NextCode"];
export type MarginCheck = Schemas["MarginCheckRead"];
export type MarkedCellIn = Schemas["MarkedCellIn"];
export type CellLabelRead = Schemas["CellLabelRead"];

export interface SheetFilters {
  type?: string;
  free_at_least?: number;
  state?: "active" | "full" | "discarded" | "all";
  q?: string;
  back_missing?: boolean;
  hide_used_up?: boolean;
}

/** `GET /api/v1/sheets` answers at most this many sheets per request, with `Link` to the next page (D31). */
export const SHEET_PAGE_SIZE = 500;
/**
 * The most pages `useSheets` reads: `sheets.max_active` is at most 10000 active sheets, 500 per page. The setting
 * itself is admin-only, so the bound is its largest value.
 */
export const MAX_SHEET_PAGES = Math.ceil(10000 / SHEET_PAGE_SIZE);

/** The first page of a filtered list and what the server says about the rest (the sheets page). */
export interface SheetPage {
  rows: SheetSummary[];
  /** More sheets match than this page holds (the server sent `Link`). */
  more: boolean;
  /** With `hide_used_up`: the used-up sheets it left out, over all pages (`X-Used-Up-Hidden`). */
  usedUpHidden: number;
}

const post = <T>(path: string, json?: unknown) => apiFetch<T>(path, { method: "POST", json });
const encode = encodeURIComponent;

/**
 * Each page is its own snapshot: a sheet whose free cells change between two requests can move across the page
 * boundary and come back twice. The first answer for a code wins (OC-34 order: the earlier page is the earlier rank).
 */
export function uniqueByCode(rows: SheetSummary[]): SheetSummary[] {
  const seen = new Set<string>();
  return rows.filter((row) => !seen.has(row.code) && (seen.add(row.code), true));
}

/** Every sheet that matches, all pages (the print dialog, the notifications): nothing beyond 500 is lost. */
export const useSheets = (filters: SheetFilters = {}, enabled = true) =>
  useQuery({
    queryKey: sheetsKey(filters),
    queryFn: async () => uniqueByCode(await fetchAllPages<SheetSummary>(`/api/v1/sheets${queryString({ ...filters })}`, MAX_SHEET_PAGES)),
    enabled,
  });

/** The first page only, with the server's paging headers (the sheets page: "First 500 shown"). */
export const useSheetsPage = (filters: SheetFilters = {}) =>
  useQuery({
    queryKey: sheetsKey({ ...filters, page: "first" }),
    queryFn: async (): Promise<SheetPage> => {
      const { data, headers } = await apiFetchWithHeaders<SheetSummary[]>(`/api/v1/sheets${queryString({ ...filters })}`);
      const hidden = Number(headers.get("X-Used-Up-Hidden") ?? "0");
      return { rows: data ?? [], more: nextLink(headers) !== null, usedUpHidden: Number.isFinite(hidden) ? hidden : 0 };
    },
  });

export type PurgeRequest = Schemas["PurgeRequest"];
export type PurgeResult = Schemas["PurgeResult"];

/** `POST /api/v1/sheets/purge` (admin): a dry run unless `dry_run` is false. */
export function usePurgeSheets() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: PurgeRequest) => post<PurgeResult>("/api/v1/sheets/purge", body),
    onSuccess: (result) => {
      if (!result.dry_run) refreshAfterWrite(client);
    },
  });
}

export const useSheet = (code: string) =>
  useQuery({
    queryKey: sheetKey(code),
    queryFn: () => apiFetch<SheetRead>(`/api/v1/sheets/${encode(code)}`),
    enabled: !!code,
  });

/** What was printed on one cell (#248). Read only when the cell is opened, never for the grid. */
export const useCellLabel = (code: string, cell: number, enabled = true) =>
  useQuery({
    queryKey: cellLabelKey(code, cell),
    queryFn: () => apiFetch<CellLabelRead>(`/api/v1/sheets/${encode(code)}/cells/${cell}`),
    enabled,
    retry: false,
  });

/**
 * The cell's stored label drawn at cell size, as a data URL. Asked for only when the cell is opened: the page never
 * renders on load (#248). It is not asked again by itself; a failed drawing waits for "Draw it again".
 */
export const useCellPreview = (code: string, cell: number, stamp: string | null, enabled = true) =>
  useQuery({
    queryKey: cellPreviewKey(code, cell, stamp),
    queryFn: () => apiFetch<Blob>(`/api/v1/sheets/${encode(code)}/cells/${cell}/preview.png`, { as: "blob" }).then(toDataUrl),
    enabled,
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });

/** The code the next sheet of this type will get, and a hint for the ID placement. */
export const useNextCode = (typeKey: string | null) =>
  useQuery({
    queryKey: nextCodeKey(typeKey ?? ""),
    queryFn: () => apiFetch<NextCode>(`/api/v1/sheets/next-code${queryString({ type: typeKey })}`),
    enabled: !!typeKey,
  });

/** Whether the margin can hold the sheet ID on this printer and tray (the band depends on the tray's calibration). */
export const useMarginCheck = (typeKey: string | null, printer: string | null, tray: string | null) =>
  useQuery({
    queryKey: marginCheckKey(typeKey ?? "", printer ?? "", tray),
    queryFn: () => apiFetch<MarginCheck>(`/api/v1/sheets/margin-check${queryString({ type: typeKey, printer, tray })}`),
    enabled: !!typeKey && !!printer,
  });

/**
 * What a sheet write changes besides the sheet itself: the lists and the type's usage. The sheet's
 * own key is not invalidated: the writes that answer with the sheet put it into the cache.
 */
function refreshAfterWrite(client: QueryClient) {
  void client.invalidateQueries({ queryKey: sheetsListKey });
  void client.invalidateQueries({ queryKey: typesListKey });
}

export function useCreateSheet() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: SheetCreate) => post<SheetCreated>("/api/v1/sheets", body),
    onSettled: () => {
      refreshAfterWrite(client);
      void client.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

export function useDiscardSheet() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (code: string) => post<SheetRead>(`/api/v1/sheets/${encode(code)}/discard`),
    onSuccess: (sheet, code) => client.setQueryData(sheetKey(code), sheet),
    onSettled: () => refreshAfterWrite(client),
  });
}

/** A cell write answers with the whole sheet; it goes into the cache so the grid is current at once. */
function useCellsWrite<V extends { code: string }>(action: string, body: (v: V) => unknown) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: V) => post<SheetRead>(`/api/v1/sheets/${encode(v.code)}/cells/${action}`, body(v)),
    onSuccess: (sheet, v) => client.setQueryData(sheetKey(v.code), sheet),
    onSettled: () => refreshAfterWrite(client),
  });
}

export const useMarkCells = () =>
  useCellsWrite<{ code: string; cells: MarkedCellIn[] }>("mark", ({ cells }) => ({ cells }));
export const useUnmarkCells = () => useCellsWrite<{ code: string; cells: number[] }>("unmark", ({ cells }) => ({ cells }));
export const useResolveCells = () =>
  useCellsWrite<{ code: string; cells: number[]; outcome: "printed" | "not_printed" }>("resolve", ({ cells, outcome }) => ({
    cells,
    outcome,
  }));

/**
 * Settles every unconfirmed cell at once. `expectedCells` are the cells the person was shown: when the sheet's
 * unconfirmed cells are others now, also as many, nothing is settled. Their number goes along for an older hub.
 */
export const useResolveAllCells = () =>
  useCellsWrite<{ code: string; outcome: "printed" | "not_printed"; expectedCells: number[] }>("resolve-all", ({ outcome, expectedCells }) => ({
    outcome,
    expected_count: expectedCells.length,
    expected_cells: expectedCells,
  }));

/**
 * The plan for a print onto sheets, rendered by the server. The key sits outside `["printers", …]`
 * (see keys.ts); `sheet.updated` refreshes it only when a placement names that sheet.
 */
/** How often a preview refused with `too-many-previews` is asked again before the refusal is shown (#339). */
export const PREVIEW_RETRIES = 5;

const isTooManyPreviews = (error: unknown) => error instanceof ApiError && error.code === "too-many-previews";

/** Only `too-many-previews` is asked again: one preview per key runs at a time, so the next one is a moment away. */
export const previewRetry = (failures: number, error: unknown) => isTooManyPreviews(error) && failures < PREVIEW_RETRIES;

/** The wait the server names (`Retry-After`), 2 s without one; never under 1 s, never over 30 s. */
export const previewRetryDelay = (_failures: number, error: unknown) => {
  const seconds = error instanceof ApiError && error.retryAfterSeconds !== null ? error.retryAfterSeconds : 2;
  return Math.min(30, Math.max(1, seconds)) * 1000;
};

export const useSheetPreview = (printerId: string, request: SheetPrintRequest, enabled = true) =>
  useQuery({
    queryKey: sheetPreviewKey(printerId, request),
    queryFn: () => post<SheetPreview>(`/api/v1/print/${encode(printerId)}/sheet/preview`, request),
    enabled,
    retry: previewRetry,
    retryDelay: previewRetryDelay,
    refetchOnWindowFocus: false,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

export function usePrintSheets(printerId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (request: SheetPrintRequest) => post<SheetPrintResponse>(`/api/v1/print/${encode(printerId)}/sheet`, request),
    onSuccess: (response) => void watchPrint({ kind: "sheet", printerId, jobIds: response.pages.map((p) => p.job_id) }),
    // A partial print (`print_interrupted`, or the failing page's own error) queued pages that keep printing: they get an entry too.
    onError: (error) => {
      const queued = queuedJobs(error);
      if (queued) watchPrint({ kind: "sheet", printerId, jobIds: queued });
    },
    // A partial print also queued pages, so this runs on failure too.
    onSettled: () => {
      refreshAfterWrite(client);
      void client.invalidateQueries({ queryKey: [SHEET_PREVIEW_KEY] });
      void client.invalidateQueries({ queryKey: ["jobs"] });
      void client.invalidateQueries({ queryKey: ["printers", printerId, "queue"] });
      // The status names the tray the newest sheet page used (#344).
      void client.invalidateQueries({ queryKey: statusKey(printerId) });
    },
  });
}

// ---------------------------------------------------------------- the code on the back (#350)

export type SheetBackPrint = Schemas["SheetBackPrint"];
export type PageJobQueued = Schemas["PageJobQueued"];
export type TrayLoadingRead = Schemas["TrayLoadingRead"];

/** "Print sheet code" / "Print again": queues the code strip on the back of an existing sheet; the caller watches the job. */
export function usePrintBackSide() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ code, body }: { code: string; body: SheetBackPrint }) => post<PageJobQueued>(`/api/v1/sheets/${encode(code)}/back-side`, body),
    // The caller registers the job (with its own live line), so it is watched once (#350 review M6).
    onSettled: (_d, _e, { code }) => {
      refreshAfterWrite(client);
      void client.invalidateQueries({ queryKey: sheetKey(code) });
      void client.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

/** "Yes, it is printed": only this marks the code on the back as printed. */
export function useConfirmBackSide() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (code: string) => post<SheetRead>(`/api/v1/sheets/${encode(code)}/back-side/confirm`),
    onSuccess: (sheet, code) => client.setQueryData(sheetKey(code), sheet),
    onSettled: () => refreshAfterWrite(client),
  });
}

/** "Reprint margin code": queues a page with only the margin code of a printed margin sheet, and watches it. */
export function usePrintMarginId() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ code, body }: { code: string; body: SheetBackPrint }) => post<PageJobQueued>(`/api/v1/sheets/${encode(code)}/margin-id`, body),
    onSuccess: (queued, { body }) => void watchPrint({ kind: "sheet", printerId: body.printer, jobIds: [queued.job_id] }),
    onSettled: (_d, _e, { code, body }) => {
      void client.invalidateQueries({ queryKey: sheetKey(code) });
      void client.invalidateQueries({ queryKey: ["jobs"] });
      void client.invalidateQueries({ queryKey: ["printers", body.printer, "queue"] });
    },
  });
}

const loadingPath = (printerId: string, tray: string) => `/api/v1/printers/${encode(printerId)}/trays/${encode(tray)}/loading`;

/** Stores how a tray takes paper; the capabilities carry it from then on. */
export function useSetTrayLoading() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ printerId, tray, loading }: { printerId: string; tray: string; loading: TrayLoadingRead }) =>
      apiFetch<TrayLoadingRead>(loadingPath(printerId, tray), { method: "PUT", json: loading }),
    onSettled: (_d, _e, { printerId }) => void client.invalidateQueries({ queryKey: capabilitiesKey(printerId) }),
  });
}

/** Prints the loading test page of a tray. */
export function usePrintLoadingTest() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ printerId, tray }: { printerId: string; tray: string }) => post<PageJobQueued>(`${loadingPath(printerId, tray)}/test-page`),
    onSettled: () => void client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}
