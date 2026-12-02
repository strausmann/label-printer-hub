// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useMutationState, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { INFO_KEY } from "../../app/session";
import { printersKey } from "../printers/api";
import { bumpWebAddressVersion } from "../lookup/useCartCheck";

export type SettingView = components["schemas"]["SettingView"];
export type AdminPrinter = components["schemas"]["app__api__routes__admin_printers_api__PrinterRead"];
export type PrinterCreate = components["schemas"]["PrinterCreatePayload"];
export type PrinterUpdate = components["schemas"]["PrinterUpdatePayload"];
export type IppProbeSummary = components["schemas"]["ProbeSummary"];
export type TrayIn = components["schemas"]["TrayIn"];
export type ApiKey = components["schemas"]["ApiKeyRead"];
export type ApiKeyCreated = components["schemas"]["ApiKeyCreateResponse"];
export type IntegrationTestResult = components["schemas"]["IntegrationTestResult"];
export type LogEntry = components["schemas"]["LogEntry"];
export type PrinterModel = components["schemas"]["PrinterModelRead"];

export const settingsKey = ["settings"] as const;
export const adminPrintersKey = ["admin", "printers"] as const;
export const apiKeysKey = ["admin", "api-keys"] as const;
export const printerModelsKey = ["admin", "printer-models"] as const;

export const useSettings = () =>
  useQuery({ queryKey: settingsKey, queryFn: () => apiFetch<SettingView[]>("/api/v1/settings") });

/** PUT only what changed. The answer is the fresh list; the sidebar's integration entries follow `/api/v1/info`. */
export function useSaveSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      apiFetch<SettingView[]>("/api/v1/settings", { method: "PUT", json: { values } }),
    onSuccess: (fresh, values) => {
      client.setQueryData(settingsKey, fresh);
      void client.invalidateQueries({ queryKey: INFO_KEY });
      // A public web address (#247) decides the "Open in" link and the code a print carries. What an open item, its
      // preview (cached for a minute) and the cart's verdicts hold was drawn under the old address, so it is asked again.
      for (const key of Object.keys(values)) {
        const app = /^integrations\.([a-z]+)\.web_url$/.exec(key)?.[1];
        if (!app) continue;
        void client.invalidateQueries({ queryKey: ["lookup", app] });
        void client.invalidateQueries({ queryKey: ["preview", app] });
        bumpWebAddressVersion(client);
        if (app === "grocy") void client.invalidateQueries({ queryKey: ["grocy-object"] });
      }
    },
  });
}

export const useTestIntegration = (name: string) =>
  useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      apiFetch<IntegrationTestResult>(`/api/v1/settings/integrations/${encodeURIComponent(name)}/test`, { method: "POST", json: { values } }),
  });

/** The printer models the hub has a driver for (#413): the model choice of the printer form. They change only with the hub. */
export const usePrinterModels = (enabled = true) =>
  useQuery({
    queryKey: printerModelsKey,
    queryFn: () => apiFetch<PrinterModel[]>("/api/v1/printer-models"),
    staleTime: Infinity,
    enabled,
  });

export const useAdminPrinters = () =>
  useQuery({
    queryKey: adminPrintersKey,
    queryFn: () => apiFetch<AdminPrinter[]>("/api/v1/admin/printers?include_disabled=true"),
  });

/** Keys of the printer writes, so a list row can ask which printers have a change in flight (see `usePrintersInFlight`). */
const PRINTER_UPDATE_KEY = ["admin-printers", "update"] as const;
const PRINTER_TOGGLE_KEY = ["admin-printers", "toggle"] as const;

/**
 * The slugs of the printers whose save, enable or disable has been sent and not answered. The hub answers
 * a disable only after the printer's current job is done, so this can last a while.
 */
export function usePrintersInFlight(): ReadonlySet<string> {
  const slugs = useMutationState({
    filters: { status: "pending", predicate: (m) => m.options.mutationKey?.[0] === "admin-printers" },
    select: (m) => (m.state.variables as { slug?: string } | undefined)?.slug,
  });
  return new Set(slugs.filter((slug): slug is string => typeof slug === "string"));
}

/** Create, update or switch a printer; the shell's printer lists refresh too. */
export function usePrinterAdmin() {
  const client = useQueryClient();
  const done = () => {
    void client.invalidateQueries({ queryKey: adminPrintersKey });
    void client.invalidateQueries({ queryKey: printersKey });
  };
  return {
    create: useMutation({
      mutationFn: (body: PrinterCreate) => apiFetch<AdminPrinter>("/api/v1/admin/printers", { method: "POST", json: body }),
      onSuccess: done,
    }),
    update: useMutation({
      mutationKey: PRINTER_UPDATE_KEY,
      mutationFn: ({ slug, body }: { slug: string; body: PrinterUpdate }) =>
        apiFetch<AdminPrinter>(`/api/v1/admin/printers/${encodeURIComponent(slug)}`, { method: "PUT", json: body }),
      onSuccess: done,
    }),
    toggle: useMutation({
      mutationKey: PRINTER_TOGGLE_KEY,
      mutationFn: ({ slug, enable }: { slug: string; enable: boolean }) =>
        apiFetch<AdminPrinter>(`/api/v1/admin/printers/${encodeURIComponent(slug)}/${enable ? "enable" : "disable"}`, { method: "POST" }),
      onSuccess: done,
    }),
  };
}

/** "Read printer": asks the printer at the address what it can do. Nothing is saved. */
export const useProbeIpp = () =>
  useMutation({
    mutationFn: (body: { uri: string; tls_verify: boolean }) =>
      apiFetch<IppProbeSummary>("/api/v1/admin/printers/ipp/probe", { method: "POST", json: body }),
  });

export const useApiKeys = () =>
  useQuery({ queryKey: apiKeysKey, queryFn: () => apiFetch<ApiKey[]>("/api/v1/admin/api-keys") });

export function useApiKeyAdmin() {
  const client = useQueryClient();
  const done = () => client.invalidateQueries({ queryKey: apiKeysKey });
  return {
    create: useMutation({
      mutationFn: (body: { name: string; scopes: string[]; allowed_printer_ids?: string[] }) =>
        apiFetch<ApiKeyCreated>("/api/v1/admin/api-keys", { method: "POST", json: body }),
      onSuccess: done,
    }),
    // Which printers a key may print on (#283); an empty list is every printer.
    setPrinters: useMutation({
      mutationFn: ({ id, allowed }: { id: string; allowed: string[] }) =>
        apiFetch<ApiKey>(`/api/v1/admin/api-keys/${encodeURIComponent(id)}`, { method: "PATCH", json: { allowed_printer_ids: allowed } }),
      onSuccess: done,
    }),
    revoke: useMutation({
      mutationFn: (id: string) => apiFetch<void>(`/api/v1/admin/api-keys/${encodeURIComponent(id)}`, { method: "DELETE" }),
      onSuccess: done,
    }),
  };
}

export const useLogs = () =>
  useQuery({ queryKey: ["system", "logs"], queryFn: () => apiFetch<LogEntry[]>("/api/v1/system/logs?limit=200") });

export interface Health {
  status: string;
  version: string;
  revision: string;
  build_date: string;
}
export interface Readiness {
  status: "ready" | "degraded" | "not-ready";
  checks: Record<string, { status: "ok" | "fail" | "skipped" | "stale"; detail?: string | null }>;
}

export const useHealth = () =>
  useQuery({ queryKey: ["system", "healthz"], queryFn: () => apiFetch<Health>("/healthz"), retry: false });

/** `/readiness` answers 503 with a full body when not ready; that body is the answer, not an error. */
export const useReadiness = () =>
  useQuery({
    queryKey: ["system", "readiness"],
    retry: false,
    queryFn: async (): Promise<Readiness> => {
      let response: Response;
      try {
        response = await fetch("/readiness", { credentials: "same-origin", headers: { Accept: "application/json" } });
      } catch {
        throw new ApiError(0, "network_error", "Network error");
      }
      if (response.status !== 200 && response.status !== 503) throw new ApiError(response.status, null, `HTTP ${response.status}`);
      return (await response.json()) as Readiness;
    },
  });
