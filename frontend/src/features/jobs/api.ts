// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import type { Job } from "../printers/api";
import { sheetKey } from "../sheets/keys";

export type { Job };

/*
 * Every key starts with `["jobs"]`, the prefix the live-event hook invalidates, so a job
 * event refreshes the list and the open job without any extra wiring.
 */
export const jobsListKey = (state: string | null, calibration?: string) =>
  calibration ? (["jobs", "list", state ?? "all", { calibration }] as const) : (["jobs", "list", state ?? "all"] as const);
export const jobKey = (id: string) => ["jobs", id] as const;

export const JOB_LIMIT = 100;

/** `calibration`: only the jobs printed with that calibration history entry (#336). */
export function useJobs(state: string | null, calibration?: string) {
  const query = new URLSearchParams({ limit: String(JOB_LIMIT) });
  if (state) query.set("state", state);
  if (calibration) query.set("calibration", calibration);
  return useQuery({ queryKey: jobsListKey(state, calibration), queryFn: () => apiFetch<Job[]>(`/api/v1/jobs?${query}`) });
}

export const useJob = (id: string, enabled = true) =>
  useQuery({ queryKey: jobKey(id), queryFn: () => apiFetch<Job>(`/api/v1/jobs/${encodeURIComponent(id)}`), enabled: enabled && id !== "" });

/** Refreshes every job view and the printer queues they feed. */
function useRefreshJobs() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: ["jobs"] });
    void client.invalidateQueries({ queryKey: ["printers"] });
  };
}

/**
 * Retries in flight, by job id. A page line and the notification stack can both offer Retry for the same
 * failed job; whoever presses second joins the first request instead of cloning the job (and printing) twice.
 */
const retrying = new Map<string, Promise<Job>>();

/** Retry clones the job into a new queued one; the answer is that new job. */
export function useRetryJob() {
  const refresh = useRefreshJobs();
  return useMutation({
    mutationFn: (id: string) => {
      let request = retrying.get(id);
      if (!request) {
        request = apiFetch<Job>(`/api/v1/jobs/${encodeURIComponent(id)}/retry`, { method: "POST" }).finally(() => retrying.delete(id));
        retrying.set(id, request);
      }
      return request;
    },
    onSettled: refresh,
  });
}

export type TapeRunRead = components["schemas"]["TapeRunRead"];
export type ReprintResponse = components["schemas"]["ReprintResponse"];

/** Starts the next sub-job of a tape batch (#277). */
export function useContinueBatch() {
  const refresh = useRefreshJobs();
  return useMutation({
    mutationFn: (batchId: string) => apiFetch<TapeRunRead>(`/api/v1/batches/${encodeURIComponent(batchId)}/continue`, { method: "POST" }),
    onSettled: refresh,
  });
}

/** Reprints a stopped tape batch from a label (#277); the answer has the new jobs and the run's order. */
export function useReprintBatch() {
  const refresh = useRefreshJobs();
  return useMutation({
    mutationFn: ({ batchId, fromLabel }: { batchId: string; fromLabel: number }) =>
      apiFetch<ReprintResponse>(`/api/v1/batches/${encodeURIComponent(batchId)}/reprint`, { method: "POST", json: { from_label: fromLabel } }),
    onSettled: refresh,
  });
}

/** Gives up a held tape batch: its waiting labels are cancelled, the run is forgotten (#277). */
export function useDiscardBatch() {
  const refresh = useRefreshJobs();
  return useMutation({
    mutationFn: (batchId: string) => apiFetch<null>(`/api/v1/batches/${encodeURIComponent(batchId)}/discard`, { method: "POST" }),
    onSettled: refresh,
  });
}

/** Tape batches that wait for an action (#277). Under `["jobs"]`: every job event refreshes it. */
export const heldRunsKey = ["jobs", "held-runs"] as const;
export const useHeldRuns = () => useQuery({ queryKey: heldRunsKey, queryFn: () => apiFetch<TapeRunRead[]>("/api/v1/batches/runs/held") });

export type CellsReleased = components["schemas"]["CellsReleased"];

/**
 * Releases the reserved cells of a page job that is not running (#298, admin). The job (its record) and the sheet
 * (its cells) are read again either way: a 409 means the state changed since they were shown.
 */
export function useReleaseCells(sheetCode: string | null) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiFetch<CellsReleased>(`/api/v1/jobs/${encodeURIComponent(id)}/release-cells`, { method: "POST" }),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["jobs"] });
      if (sheetCode) void client.invalidateQueries({ queryKey: sheetKey(sheetCode) });
    },
  });
}

export function useCancelJobById() {
  const refresh = useRefreshJobs();
  return useMutation({
    mutationFn: (id: string) => apiFetch<Job>(`/api/v1/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
    onSettled: refresh,
  });
}
