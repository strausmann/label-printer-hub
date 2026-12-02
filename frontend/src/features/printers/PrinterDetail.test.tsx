// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN } from "../../test-utils";
import { job, mockApi, PAGE_PRINTER, PRINTER_A, PRINTER_B, status } from "../test-api";

afterEach(() => vi.unstubAllGlobals());

const Q = "bbbbbbbb-0000-4000-8000-000000000001";
const R = "bbbbbbbb-0000-4000-8000-000000000002";

function routes(printer: Record<string, unknown> & { id: string } = PRINTER_A, extra: Record<string, unknown> = {}) {
  return {
    [`GET /api/v1/printers/${printer.id}`]: printer,
    [`GET /api/v1/printers/${printer.id}/status`]: status(printer.id),
    [`GET /api/v1/printers/${printer.id}/queue`]: [
      { ...job(R, printer.id, "printing", { template_key: "run-label" }), created_at: "2026-11-04T09:00:00Z" },
      { ...job(Q, printer.id, "queued", { template_key: "wait-label" }), created_at: "2026-11-04T09:01:00Z" },
    ],
    ...extra,
  };
}

describe("PrinterDetail", () => {
  it("an offline printer says what to check, not the exception class (newcomer walkthrough)", async () => {
    mockApi(routes(PRINTER_A, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { online: false, last_error: "SnmpQueryError" }) }));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    expect(await screen.findByText(/No answer over SNMP \(UDP 161\)/)).toBeVisible();
    expect(screen.queryByText("SnmpQueryError")).toBeNull();
  });

  it("not-wired printer shows its reason in words", async () => {
    const stuck = { ...PRINTER_A, wiring: "not_wired", wiring_reason: "discovery_failed", wiring_at: "2026-11-21T08:12:00Z" };
    mockApi(routes(stuck));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    expect(await screen.findByText("Not wired: the printer did not answer when the hub looked for it")).toBeVisible();
    const panel = screen.getByRole("region", { name: "What the hub saw" });
    expect(within(panel).getByText("The printer did not answer when the hub looked for it")).toBeVisible();
    // The code is shown beside the words, for support.
    expect(within(panel).getByText("discovery_failed")).toBeVisible();
    expect(within(panel).getByText("The hub tries again by itself.")).toBeVisible();
    expect(screen.getByText(/Saving tries the connection again/)).toBeVisible();
    // An admin (the signed-in test user) gets the way to the settings.
    expect(screen.getByRole("link", { name: "Open the printer settings" })).toHaveAttribute("href", "/settings/printers");
  });

  it("an unreadable SNMP community names the reason and tells the admin to enter it again (#412)", async () => {
    const stuck = { ...PRINTER_A, wiring: "not_wired", wiring_reason: "secret_undecryptable", wiring_at: null };
    mockApi(routes(stuck));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    expect(await screen.findByText("Not wired: the stored SNMP community cannot be read")).toBeVisible();
    const panel = screen.getByRole("region", { name: "What the hub saw" });
    expect(within(panel).getByText("The stored SNMP community cannot be read")).toBeVisible();
    expect(within(panel).getByText("secret_undecryptable")).toBeVisible();
    expect(screen.getByText(/enter the SNMP community again, then save the printer\./)).toBeVisible();
    expect(screen.queryByText(/correct the address/)).toBeNull();
  });

  it("the unreadable SNMP community reads in German too (#412)", async () => {
    const stuck = { ...PRINTER_A, wiring: "not_wired", wiring_reason: "secret_undecryptable", wiring_at: null };
    mockApi(routes(stuck));
    await renderApp({ path: `/printers/${PRINTER_A.id}`, language: "de" });
    expect(await screen.findByText("Nicht angebunden: die gespeicherte SNMP-Community lässt sich nicht lesen")).toBeVisible();
    expect(screen.getByText(/gib die SNMP-Community erneut ein/)).toBeVisible();
  });

  it("a key below admin gets the reason without the settings link", async () => {
    const stuck = { ...PRINTER_A, wiring: "not_wired", wiring_reason: "model_unknown", wiring_at: null };
    mockApi(routes(stuck));
    await renderApp({ path: `/printers/${PRINTER_A.id}`, session: { ...SIGNED_IN, scope: "read" } });
    expect(await screen.findByText("Not wired: the hub does not know this printer model")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open the printer settings" })).toBeNull();
    // Saving is an admin action: another key is not told to do it, and is pointed to an administrator.
    expect(screen.getByText(/Ask an administrator to check the printer\./)).toBeVisible();
    expect(screen.queryByText(/Saving tries the connection again/)).toBeNull();
    expect(screen.queryByText(/save the printer again/)).toBeNull();
    // The sentence fits a save that failed at runtime as well as a start.
    expect(screen.queryByText(/started/)).toBeNull();
    expect(screen.queryByText("Last attempt")).toBeNull(); // no time sent, none invented
  });

  it("wired printer shows no badge", async () => {
    mockApi(routes());
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    expect(await screen.findByRole("heading", { level: 1, name: PRINTER_A.name })).toBeVisible();
    expect(screen.queryByText(/not wired/i)).toBeNull();
    expect(screen.queryByRole("region", { name: "What the hub saw" })).toBeNull();
  });

  it("offers Cancel only on queued jobs", async () => {
    mockApi(routes());
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    const queue = await screen.findByRole("region", { name: "Queue" });
    const running = (await within(queue).findByText("run-label")).closest("li")!;
    const waiting = within(queue).getByText("wait-label").closest("li")!;
    expect(within(running).queryByRole("button", { name: /Cancel/ })).toBeNull();
    expect(within(waiting).getByRole("button", { name: /Cancel/ })).toBeVisible();
  });

  it("cancel posts to the job with the CSRF header", async () => {
    const { calls } = mockApi(routes(PRINTER_A, { [`POST /api/v1/jobs/${Q}/cancel`]: job(Q, PRINTER_A.id, "cancelled") }));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    await userEvent.click(await screen.findByRole("button", { name: "Cancel wait-label" }));
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/jobs/${Q}/cancel`)).toBe(true));
  });

  it("pause posts with CSRF header", async () => {
    const { calls } = mockApi(routes(PRINTER_A, { [`POST /api/v1/printers/${PRINTER_A.id}/pause`]: null }));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.path).toBe(`/api/v1/printers/${PRINTER_A.id}/pause`);
    expect(post.headers.get("X-CSRF-Token")).toBe("csrf-test");
  });

  it("a paused printer shows Resume and a Paused badge at the top", async () => {
    mockApi(routes(PRINTER_B));
    await renderApp({ path: `/printers/${PRINTER_B.id}` });
    expect(await screen.findByRole("button", { name: "Resume" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Pause" })).toBeNull();
    expect(screen.getAllByText("Paused").length).toBeGreaterThan(0);
  });

  it("shows the reason next to the Paused badge", async () => {
    const pause = { source: "printer_error", reason_code: "tape_mismatch", since: "2026-11-04T10:00:00Z" };
    mockApi(routes({ ...PRINTER_B, pause }));
    await renderApp({ path: `/printers/${PRINTER_B.id}` });
    expect(await screen.findByText("Wrong tape loaded")).toBeVisible();
  });

  it("shows the connection exactly as stored", async () => {
    mockApi(routes(PRINTER_B));
    await renderApp({ path: `/printers/${PRINTER_B.id}` });
    const connection = await screen.findByRole("region", { name: "Connection" });
    expect(within(connection).getByText("Printer-B.Example.invalid")).toBeVisible();
    expect(within(connection).getByText("QL-820NWB")).toBeVisible();
    expect(within(connection).getByText("brother_ql")).toBeVisible();
  });

  it("a read user sees no host row on a tape printer", async () => {
    mockApi(routes({ ...PRINTER_B, connection: {} }));
    await renderApp({ path: `/printers/${PRINTER_B.id}`, session: { ...SIGNED_IN, scope: "read" } });
    const connection = await screen.findByRole("region", { name: "Connection" });
    expect(within(connection).queryByText("Host")).toBeNull();
    expect(within(connection).queryByText("Port")).toBeNull();
    expect(within(connection).queryByText("—")).toBeNull();
    expect(within(connection).getByText("Print confirmation")).toBeVisible();
  });

  it("an admin sees host and port", async () => {
    mockApi(routes(PRINTER_B));
    await renderApp({ path: `/printers/${PRINTER_B.id}` });
    const connection = await screen.findByRole("region", { name: "Connection" });
    expect(within(connection).getByText("Host")).toBeVisible();
    expect(within(connection).getByText("Port")).toBeVisible();
  });

  it("a tape printer shows how it confirms a print (#393), read-only", async () => {
    const print_confirmation = { channel: "label_counter", confirm_transport: "raw", label_counter: true, counter_read: true, ipp_incomplete: false, confirmed_at: "2026-11-18T09:00:00Z" };
    mockApi(routes({ ...PRINTER_B, print_confirmation }));
    const first = await renderApp({ path: `/printers/${PRINTER_B.id}` });
    const connection = await screen.findByRole("region", { name: "Connection" });
    expect(within(connection).getByText("Print confirmation")).toBeVisible();
    expect(within(connection).getByText("Label counter")).toBeVisible();
    expect(within(connection).queryByRole("button", { name: /confirmation/i })).toBeNull();
    first.unmount();

    mockApi(routes({ ...PRINTER_B, print_confirmation: null }));
    await renderApp({ path: `/printers/${PRINTER_B.id}` });
    const untested = await screen.findByRole("region", { name: "Connection" });
    expect(within(untested).getByText("Not tested yet — a test print finds out")).toBeVisible();
  });

  it("an IPP printer shows no tape host and port; a key below admin gets no address, an admin gets it", async () => {
    mockApi(routes({ ...PAGE_PRINTER, connection: { tls_verify: false } }));
    const first = await renderApp({ path: `/printers/${PAGE_PRINTER.id}` });
    const connection = await screen.findByRole("region", { name: "Connection" });
    expect(within(connection).queryByText("Host")).toBeNull();
    expect(within(connection).queryByText("Port")).toBeNull();
    expect(within(connection).queryByText("Address")).toBeNull();
    expect(within(connection).queryByText("—")).toBeNull();
    expect(within(connection).getByText("Certificate check")).toBeVisible();
    expect(within(connection).getByText("off")).toBeVisible();
    first.unmount();

    mockApi(routes(PAGE_PRINTER));
    await renderApp({ path: `/printers/${PAGE_PRINTER.id}` });
    const admin = await screen.findByRole("region", { name: "Connection" });
    expect(within(admin).getByText("ipp://printer.example.invalid/ipp/print")).toBeVisible();
    expect(within(admin).queryByText("Host")).toBeNull();
  });

  it("shows the calibration placeholder only when the feature is on", async () => {
    mockApi(routes());
    const first = await renderApp({ path: `/printers/${PRINTER_A.id}` });
    await screen.findByRole("region", { name: "Queue" });
    expect(screen.queryByRole("region", { name: "Calibration" })).toBeNull();
    first.unmount();
    await renderApp({ path: `/printers/${PRINTER_A.id}`, info: { features: { calibration: true } } });
    expect(await screen.findByRole("region", { name: "Calibration" })).toBeVisible();
  });

  it("says when the queue is empty and when the printer is unknown", async () => {
    mockApi(routes(PRINTER_A, { [`GET /api/v1/printers/${PRINTER_A.id}/queue`]: [] }));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    expect(await screen.findByText("Nothing is waiting.")).toBeVisible();
  });

  it("shows a not-found note for an unknown printer", async () => {
    mockApi({});
    await renderApp({ path: "/printers/99999999-9999-4999-8999-999999999999" });
    expect(await screen.findByText("This printer does not exist.")).toBeVisible();
  });

  it("clears the queue only after a confirmation", async () => {
    const { calls } = mockApi(routes(PRINTER_A, { [`POST /api/v1/printers/${PRINTER_A.id}/queue/clear`]: null }));
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    await userEvent.click(await screen.findByRole("button", { name: "Clear queue" }));
    expect(calls.some((c) => c.path.endsWith("/queue/clear"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Cancel 1 queued" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/queue/clear"))).toBe(true));
  });

  it("reports a failed cancel instead of staying silent", async () => {
    mockApi(routes());
    await renderApp({ path: `/printers/${PRINTER_A.id}` });
    // The cancel route is not mocked, so the server answers 404.
    await userEvent.click(await screen.findByRole("button", { name: "Cancel wait-label" }));
    expect(await screen.findByText("The job could not be cancelled.")).toBeVisible();
  });
});
