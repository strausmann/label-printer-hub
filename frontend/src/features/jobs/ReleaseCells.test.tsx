// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { apiErrorBody, job, mockApi, PAGE_PRINTER, respond, sheetRead } from "../test-api";
import { routes as sheetRoutes, sheet as summary } from "../sheets/print/testkit";
import { releaseRecordOf } from "./ReleaseCells";

afterEach(() => vi.unstubAllGlobals());
widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });

const ID = "dddddddd-0000-4000-8000-000000000001";
const OTHER = "dddddddd-0000-4000-8000-000000000009";
const CODE = "L4736-0002";
const RELEASE = `POST /api/v1/jobs/${ID}/release-cells`;
const ADMIN = { ...SIGNED_IN, scope: "admin" as const };
const PRINT = { ...SIGNED_IN, scope: "print" as const };

const payload = { kind: "sheet_page", detail: { sheet_code: CODE, cells: [{ cell: 4 }, { cell: 5 }], job_summary: { sheet_code: CODE, cell_count: 2 } } };

/** Cells 4 and 5 reserved for the job, 6 for another one. */
function sheetHeld() {
  const s = sheetRead(CODE, { reserved: [4, 5, 6] });
  s.cells = s.cells.map((c) => ({ ...c, job_id: c.cell === 6 ? OTHER : ID }));
  return s;
}

function jobRoutes(state: string, extra: Record<string, unknown> = {}, result: Record<string, unknown> | null = { started: true }) {
  return {
    [`GET /api/v1/jobs/${ID}`]: job(ID, PAGE_PRINTER.id, state, { template_key: null, payload, result, error: "ipp_aborted: x" }),
    "GET /api/v1/printers": [PAGE_PRINTER],
    [`GET /api/v1/sheets/${CODE}`]: sheetHeld(),
    ...extra,
  };
}

const released = { job_id: ID, freed: [], unconfirmed: [4, 5], used: [] };

describe("release the cells in the job view", () => {
  it("confirmation names the cells", async () => {
    mockApi(jobRoutes("failed"));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    const section = await screen.findByRole("region", { name: "Release the cells" });
    expect(within(section).getByText("The job ended without settling 2 cells.")).toBeVisible();

    await userEvent.click(within(section).getByRole("button", { name: "Release the cells" }));

    const dialog = await screen.findByRole("alertdialog", { name: "Release the cells" });
    // Only the job's own cells, not cell 6 of the other job.
    expect(within(dialog).getByText(`Release cells 4, 5 on sheet ${CODE}?`)).toBeVisible();
    expect(within(dialog).getByText(/A cell that may have printed becomes unconfirmed/)).toBeVisible();
  });

  it("names a single cell in the singular", async () => {
    const one = sheetRead(CODE, { reserved: [4] });
    one.cells = one.cells.map((c) => ({ ...c, job_id: ID }));
    mockApi(jobRoutes("failed", { [`GET /api/v1/sheets/${CODE}`]: one }));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    await userEvent.click(await screen.findByRole("button", { name: "Release the cells" }));
    expect(await screen.findByText(`Release cell 4 on sheet ${CODE}?`)).toBeVisible();
  });

  it("releases on confirm and shows what the cells became", async () => {
    const { calls } = mockApi(jobRoutes("failed", { [RELEASE]: released }));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    await userEvent.click(await screen.findByRole("button", { name: "Release the cells" }));
    const dialog = await screen.findByRole("alertdialog");

    await userEvent.click(within(dialog).getByRole("button", { name: "Release" }));

    expect(await screen.findByText("Unconfirmed 4, 5")).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.filter((c) => c.method === "POST" && c.path === `/api/v1/jobs/${ID}/release-cells`)).toHaveLength(1);
  });

  it("Cancel closes the confirmation without a request", async () => {
    const { calls } = mockApi(jobRoutes("failed", { [RELEASE]: released }));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    await userEvent.click(await screen.findByRole("button", { name: "Release the cells" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("says so when the hub refuses because the job still runs", async () => {
    mockApi(jobRoutes("printing", { [RELEASE]: () => respond(409, apiErrorBody("job_running", "The job is still running.")) }, { started: false }));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    const section = await screen.findByRole("region", { name: "Release the cells" });
    expect(within(section).getByText(/The job still says it is running and holds 2 cells/)).toBeVisible();
    await userEvent.click(within(section).getByRole("button", { name: "Release the cells" }));
    const dialog = await screen.findByRole("alertdialog");

    await userEvent.click(within(dialog).getByRole("button", { name: "Release" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("The job is still running. Its cells are settled when it ends.");
  });

  it("asks to try again while a print is still being submitted", async () => {
    mockApi(jobRoutes("failed", { [RELEASE]: () => respond(409, apiErrorBody("job_pending", "A print is being submitted.")) }));
    await renderApp({ path: `/jobs/${ID}`, session: ADMIN });
    await userEvent.click(await screen.findByRole("button", { name: "Release the cells" }));
    const dialog = await screen.findByRole("alertdialog");

    await userEvent.click(within(dialog).getByRole("button", { name: "Release" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("A print is being sent to the printer right now and may own these cells. Try again in a moment.");
  });

  it("is not offered below admin", async () => {
    mockApi(jobRoutes("failed"));
    await renderApp({ path: `/jobs/${ID}`, session: PRINT });
    await screen.findByRole("region", { name: "Sheet page" });
    expect(screen.queryByRole("button", { name: "Release the cells" })).toBeNull();
  });

  it("shows the release recorded on the job", async () => {
    const record = { by: "alice", at: "2026-11-30T10:00:00+00:00", freed: [4], unconfirmed: [5], used: [] };
    mockApi(jobRoutes("failed", { [`GET /api/v1/sheets/${CODE}`]: sheetRead(CODE, { unconfirmed: [5] }) }, { started: true, cells_released: record }));
    await renderApp({ path: `/jobs/${ID}`, session: PRINT });
    expect(await screen.findByText(/Cells released by alice on/)).toHaveTextContent("Freed 4 · unconfirmed 5");
  });
});

describe("release record in German", () => {
  it("names the freed cells „frei“, not with the word of the action", async () => {
    const record = { by: "alice", at: "2026-11-30T10:00:00+00:00", freed: [4], unconfirmed: [5], used: [] };
    mockApi(jobRoutes("failed", { [`GET /api/v1/sheets/${CODE}`]: sheetRead(CODE, { unconfirmed: [5] }) }, { started: true, cells_released: record }));
    await renderApp({ path: `/jobs/${ID}`, session: PRINT, language: "de" });
    expect(await screen.findByText(/Zellen freigegeben von alice am/)).toHaveTextContent("Frei 4 · unbestätigt 5");
  });
});

describe("release the cells in the cell panel", () => {
  const sheetApi = (extra: Record<string, unknown> = {}) =>
    mockApi({ ...sheetRoutes({ sheets: [summary(CODE, 3)] }), [`GET /api/v1/sheets/${CODE}`]: sheetHeld(), ...extra });

  it("offers the release of the job's cells for a reserved cell", async () => {
    sheetApi({ [`GET /api/v1/jobs/${ID}`]: job(ID, PAGE_PRINTER.id, "failed", { payload, result: { started: true } }) });
    await renderApp({ path: `/sheets/${CODE}`, session: ADMIN });
    await screen.findByRole("heading", { level: 1, name: CODE });
    await userEvent.click(screen.getByRole("gridcell", { name: /^Cell 4,/ }));

    const panel = await screen.findByRole("region", { name: "Cell 4" });
    await userEvent.click(await within(panel).findByRole("button", { name: "Release the cells" }));

    expect(await screen.findByText(`Release cells 4, 5 on sheet ${CODE}?`)).toBeVisible();
  });

  it("still offers it when the job has no row any more", async () => {
    sheetApi();
    await renderApp({ path: `/sheets/${CODE}`, session: ADMIN });
    await screen.findByRole("heading", { level: 1, name: CODE });
    await userEvent.click(screen.getByRole("gridcell", { name: /^Cell 6,/ }));

    const panel = await screen.findByRole("region", { name: "Cell 6" });
    expect(await within(panel).findByText("The job ended without settling cell 6.")).toBeVisible();
  });

  it("is not offered on a discarded sheet", async () => {
    sheetApi({ [`GET /api/v1/sheets/${CODE}`]: { ...sheetHeld(), state: "discarded", discarded_at: "2026-11-30T10:00:00Z" } });
    await renderApp({ path: `/sheets/${CODE}`, session: ADMIN });
    await screen.findByRole("heading", { level: 1, name: CODE });
    await userEvent.click(screen.getByRole("gridcell", { name: /^Cell 4,/ }));
    await screen.findByRole("region", { name: "Cell 4" });
    expect(screen.queryByRole("button", { name: "Release the cells" })).toBeNull();
  });

  it("is not offered to a print key", async () => {
    sheetApi();
    await renderApp({ path: `/sheets/${CODE}`, session: PRINT });
    await screen.findByRole("heading", { level: 1, name: CODE });
    await userEvent.click(screen.getByRole("gridcell", { name: /^Cell 4,/ }));
    await screen.findByRole("region", { name: "Cell 4" });
    expect(screen.queryByRole("button", { name: "Release the cells" })).toBeNull();
  });
});

describe("releaseRecordOf", () => {
  it("reads the record and drops values of the wrong shape", () => {
    expect(releaseRecordOf({ cells_released: { by: "a", at: "t", freed: [1, "x"], unconfirmed: null } })).toEqual({ by: "a", at: "t", freed: [1], unconfirmed: [], used: [] });
    expect(releaseRecordOf({ cells_released: { at: "t" } })).toBeNull();
    expect(releaseRecordOf(null)).toBeNull();
  });
});
