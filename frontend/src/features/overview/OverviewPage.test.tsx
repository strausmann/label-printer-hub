// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN } from "../../test-utils";
import { job, mockApi, PAGE_PRINTER, PRINTER_A, PRINTER_B, pageStatus, status } from "../test-api";

afterEach(() => vi.unstubAllGlobals());

const base = (jobs: unknown[] = []) => ({
  "GET /api/v1/printers": [PRINTER_A, PRINTER_B],
  [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
  [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id, { tape_loaded: null, tape_width_mm: null, tape_colour: null }),
  "GET /api/v1/jobs": jobs,
});

describe("Overview", () => {
  describe("a fresh install without printers (newcomer walkthrough)", () => {
    const empty = { "GET /api/v1/printers": [], "GET /api/v1/jobs": [] };

    it("shows an admin the first steps, with the printer form as the main action", async () => {
      mockApi(empty);
      await renderApp({ path: "/" });
      const panel = await screen.findByRole("region", { name: "Set up this hub" });
      const steps = within(panel).getAllByRole("listitem");
      expect(steps.map((s) => within(s).getAllByText(/./)[0]!.textContent)).toEqual(["Add a printer", "Connect an app", "Print a test label"]);
      expect(within(steps[0]!).getByRole("link", { name: "Add a printer" })).toHaveAttribute("href", "/settings/printers");
      expect(within(steps[1]!).getByRole("link", { name: "Open Settings › Integrations" })).toHaveAttribute("href", "/settings/integrations");
      expect(within(steps[2]!).queryByRole("link")).toBeNull();
      expect(within(panel).getByRole("link", { name: /Getting started on labelyard.app/ })).toHaveAttribute("href", "https://labelyard.app/install/getting-started/");
    });

    it("tells a key below admin who adds printers, without steps it cannot take", async () => {
      mockApi(empty);
      await renderApp({ path: "/", session: { ...SIGNED_IN, scope: "print" } });
      expect(await screen.findByText("No printers yet. An admin adds them under Settings › Printers.")).toBeVisible();
      expect(screen.queryByRole("region", { name: "Set up this hub" })).toBeNull();
    });

    it("is gone once a printer exists", async () => {
      mockApi(base());
      await renderApp({ path: "/" });
      await screen.findByRole("heading", { level: 2, name: "Printers" });
      expect(screen.queryByRole("region", { name: "Set up this hub" })).toBeNull();
    });
  });

  it("answers its three questions in order", async () => {
    mockApi(base());
    await renderApp({ path: "/" });
    const headings = await screen.findAllByRole("heading", { level: 2 });
    // The phone-only Integrations and Sheets tiles sit between the second and third question.
    const questions = headings.map((h) => h.textContent).filter((h) => h !== "Integrations" && h !== "Sheets");
    expect(questions.slice(0, 3)).toEqual(["Printing now", "Needs attention", "Material"]);
  });

  it("links to the sheet archive and the calibration when their features are on, for every scope", async () => {
    mockApi(base());
    for (const scope of ["read", "print", "admin"] as const) {
      const { unmount } = await renderApp({
        path: "/",
        info: { features: { sheets: true, calibration: true } },
        session: { ...SIGNED_IN, scope },
      });
      const group = await screen.findByRole("region", { name: "Sheets" });
      expect(within(group).getByRole("link", { name: "Sheet archive" })).toHaveAttribute("href", "/sheets/archive");
      expect(within(group).getByRole("link", { name: "Calibration" })).toHaveAttribute("href", "/calibration");
      unmount();
    }
  });

  it("shows each entry only while its own feature is on", async () => {
    mockApi(base());
    const only = async (features: Record<string, boolean>) => {
      const { unmount } = await renderApp({ path: "/", info: { features } });
      await screen.findByRole("heading", { level: 2, name: "Printing now" });
      // The sidebar carries the same names; the entries of the Overview are the ones in its own group.
      const group = screen.queryByRole("region", { name: "Sheets" });
      const names = group ? within(group).getAllByRole("link").map((l) => l.textContent) : [];
      unmount();
      return names;
    };
    expect(await only({ sheets: true, calibration: false })).toContain("Sheet archive");
    expect(await only({ sheets: true, calibration: false })).not.toContain("Calibration");
    expect(await only({ sheets: false, calibration: true })).toContain("Calibration");
    expect(await only({ sheets: false, calibration: true })).not.toContain("Sheet archive");
    expect(await only({ sheets: false, calibration: false })).toEqual([]);
  });

  it("lists a running job under Printing now", async () => {
    mockApi(base([job("aaaaaaaa-0000-4000-8000-000000000001", PRINTER_A.id, "printing", { template_key: "spool-label" })]));
    await renderApp({ path: "/" });
    const section = (await screen.findByRole("region", { name: "Printing now" }));
    expect(await within(section).findByText(/spool-label/)).toBeVisible();
    expect(within(section).getByText(/Workshop PT-P750W/)).toBeVisible();
  });

  it("lists a failed job under Needs attention with its reason", async () => {
    mockApi(
      base([job("aaaaaaaa-0000-4000-8000-000000000002", PRINTER_A.id, "failed", { error: "Cover open during print" })]),
    );
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Cover open during print")).toBeVisible();
    expect(within(section).getByText("Failed")).toBeVisible();
  });

  it("a printer the hub could not wire is under Needs attention, with its reason in words (#401)", async () => {
    const stuck = { ...PRINTER_A, wiring: "not_wired", wiring_reason: "model_unknown" };
    mockApi({ ...base(), "GET /api/v1/printers": [stuck, PRINTER_B] });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Workshop PT-P750W")).toBeVisible();
    expect(within(section).getByText("Not wired")).toBeVisible();
    expect(within(section).getByText("Not wired: the hub does not know this printer model.")).toBeVisible();
    expect(screen.queryByText("Nothing needs attention.")).toBeNull();
  });

  it("Needs attention lists the unresolved errors", async () => {
    const failed = "aaaaaaaa-0000-4000-8000-0000000000a1";
    const retried = "aaaaaaaa-0000-4000-8000-0000000000a2";
    const done = "aaaaaaaa-0000-4000-8000-0000000000a3";
    mockApi(
      base([
        job(failed, PRINTER_A.id, "failed", { error: "Cover open during print", template_key: "still-broken" }),
        job(retried, PRINTER_A.id, "failed", { error: "Jam", template_key: "got-fixed" }),
        job(done, PRINTER_A.id, "done", { template_key: "got-fixed", payload: { retry_of: retried } }),
      ]),
    );
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Cover open during print")).toBeVisible();
    expect(within(section).getByRole("link", { name: "still-broken" })).toBeVisible();
    // Retried to done: information in the notification centre, no longer an error here.
    expect(within(section).queryByText("Jam")).toBeNull();
    expect(within(section).queryByRole("link", { name: "got-fixed" })).toBeNull();
  });

  it("a dismissed failed job leaves the card after a reload", async () => {
    const id = "aaaaaaaa-0000-4000-8000-0000000000b1";
    mockApi(base([job(id, PRINTER_A.id, "failed", { error: "Cover open during print" })]));
    const first = await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    const item = (await within(section).findByText("Cover open during print")).closest("li")!;
    await userEvent.click(within(item).getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(within(section).queryByText("Cover open during print")).toBeNull());
    first.unmount();

    // A reload: a fresh app on the same storage.
    mockApi(base([job(id, PRINTER_A.id, "failed", { error: "Cover open during print" })]));
    await renderApp({ path: "/" });
    const again = await screen.findByRole("region", { name: "Needs attention" });
    await within(again).findByText("Office QL-820NWB");
    expect(within(again).queryByText("Cover open during print")).toBeNull();
  });

  it("ignores failures older than a day", async () => {
    const old = "2026-01-01T00:00:00Z";
    mockApi(base([job("aaaaaaaa-0000-4000-8000-000000000003", PRINTER_A.id, "failed", { error: "Old jam", updated_at: old })]));
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    await within(section).findByText("Office QL-820NWB");
    expect(within(section).queryByText("Old jam")).toBeNull();
  });

  it("shows why a printer was paused automatically", async () => {
    const pause = { source: "printer_error", reason_code: "tape_empty", since: "2026-11-04T10:00:00Z" };
    mockApi({ ...base(), "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, pause }] });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Tape is empty")).toBeVisible();
    expect(within(section).getByText("Paused")).toBeVisible();
  });

  it("shows an unknown pause code verbatim", async () => {
    const pause = { source: "printer_error", reason_code: "flux_capacitor", since: "2026-11-04T10:00:00Z" };
    mockApi({ ...base(), "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, pause }] });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    const code = await within(section).findByText("flux_capacitor");
    expect(code.tagName).toBe("CODE");
  });

  it("says a manual pause was made by the user", async () => {
    const pause = { source: "user", reason_code: "user", since: "2026-11-04T10:00:00Z" };
    mockApi({ ...base(), "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, pause }] });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Paused by user")).toBeVisible();
  });

  it("lists a printer held because a different device answered at its address", async () => {
    // The hub holds its sheet and calibration jobs until an admin decides (263-51): it needs a person most.
    mockApi({
      "GET /api/v1/printers": [PRINTER_A],
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { identity_mismatch: true }),
      "GET /api/v1/jobs": [],
    });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Workshop PT-P750W")).toBeVisible();
    expect(within(section).getByText("Different device")).toBeVisible();
    expect(within(section).queryByText("Nothing needs attention.")).toBeNull();
  });

  it("paused printer shows Resume", async () => {
    const { calls } = mockApi({ ...base(), [`POST /api/v1/printers/${PRINTER_B.id}/resume`]: null });
    await renderApp({ path: "/" });
    const section = await screen.findByRole("region", { name: "Needs attention" });
    expect(await within(section).findByText("Office QL-820NWB")).toBeVisible();
    expect(within(section).getByText("Paused")).toBeVisible();
    await userEvent.click(within(section).getByRole("button", { name: "Resume Office QL-820NWB" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/resume"))).toBe(true));
  });

  it("shows tape per printer: width, colour swatch with its name, and the empty state", async () => {
    mockApi(base());
    await renderApp({ path: "/" });
    const material = await screen.findByRole("region", { name: "Material" });
    const a = (await within(material).findByText("Workshop PT-P750W")).closest("li")!;
    expect(within(a).getByText("12 mm")).toBeVisible();
    expect(within(a).getByText("Blue")).toBeVisible();
    const b = within(material).getByText("Office QL-820NWB").closest("li")!;
    expect(within(b).getByText("No tape loaded")).toBeVisible();
  });

  it("shows printer cards linking to the detail page", async () => {
    mockApi(base());
    await renderApp({ path: "/" });
    const link = await screen.findByRole("link", { name: /Workshop PT-P750W/ });
    expect(link).toHaveAttribute("href", `/printers/${PRINTER_A.id}`);
  });

  it("says so when the printers cannot be loaded", async () => {
    mockApi({ "GET /api/v1/jobs": [] });
    await renderApp({ path: "/" });
    expect(await screen.findByText("The printers could not be loaded.")).toBeVisible();
  });

  describe("integration tiles (phone)", () => {
    const set = (snipeit: boolean, grocy: boolean, spoolman: boolean) => [
      { name: "snipeit" as const, configured: snipeit, searchable: false },
      { name: "grocy" as const, configured: grocy, searchable: false },
      { name: "spoolman" as const, configured: spoolman, searchable: false },
    ];

    it("shows a tile with the status for each configured integration, directly after Needs attention and before Material", async () => {
      mockApi(base());
      await renderApp({ path: "/", info: { integrations: set(true, true, false) } });
      const section = await screen.findByRole("region", { name: "Integrations" });
      const snipe = within(section).getByRole("link", { name: /Snipe-IT/ });
      expect(snipe).toHaveAttribute("href", "/integrations/snipeit");
      expect(within(snipe).getByText("Configured")).toBeVisible();
      expect(within(snipe).queryByText("Connected")).toBeNull();
      const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
      expect(headings.slice(0, 4)).toEqual(["Printing now", "Needs attention", "Integrations", "Material"]);
    });

    it("an admin sees no tile for an integration that is not set up", async () => {
      mockApi(base());
      await renderApp({ path: "/", info: { integrations: set(true, true, false) } });
      const section = await screen.findByRole("region", { name: "Integrations" });
      expect(within(section).queryByText(/Spoolman/)).toBeNull();
      expect(within(section).queryByText(/Not set up/)).toBeNull();
      expect(within(section).queryByRole("link", { name: /Set up/ })).toBeNull();
      expect(within(section).getAllByRole("link")).toHaveLength(2);
    });

    it("with nothing configured even an admin gets no section", async () => {
      mockApi(base());
      await renderApp({ path: "/", info: { integrations: set(false, false, false) } });
      await screen.findByRole("heading", { level: 2, name: "Printing now" });
      expect(screen.queryByRole("region", { name: "Integrations" })).toBeNull();
    });

    it("no tiles and no heading when nothing is visible", async () => {
      mockApi(base());
      await renderApp({ path: "/", info: { integrations: set(false, false, false) }, session: { ...SIGNED_IN, scope: "read" } });
      await screen.findByRole("heading", { level: 2, name: "Printing now" });
      expect(screen.queryByRole("region", { name: "Integrations" })).toBeNull();
    });
  });

  describe("page printers", () => {
    const withPage = (pageStat: Record<string, unknown>) => ({
      ...base(),
      "GET /api/v1/printers": [PRINTER_A, PAGE_PRINTER],
      [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStat,
    });
    const lowBlack = { name: "Black toner", color: "#000000", level_percent: 4, low: true, empty: false, some_remaining: false, type: "toner" };

    it("counts a printer with a low toner as running low, not empty", async () => {
      mockApi(withPage(pageStatus(PAGE_PRINTER.id, { markers: [lowBlack] })));
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Material" });
      expect(await within(section).findByText("1 printer is running low")).toBeVisible();
      expect(within(section).queryByText(/report material empty/)).toBeNull();
      expect(within(section).getByText("4 %, low")).toBeVisible();
    });

    it("the material card counts empty and low apart", async () => {
      const second = { ...PAGE_PRINTER, id: "44444444-4444-4444-8444-444444444444", name: "Second laser" };
      const third = { ...PAGE_PRINTER, id: "55555555-5555-4555-8555-555555555555", name: "Third laser" };
      const emptyBlack = { ...lowBlack, level_percent: 0, low: false, empty: true };
      mockApi({
        ...base(),
        "GET /api/v1/printers": [PRINTER_A, PAGE_PRINTER, second, third],
        [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStatus(PAGE_PRINTER.id, { markers: [emptyBlack] }),
        [`GET /api/v1/printers/${second.id}/status`]: pageStatus(second.id, { markers: [lowBlack] }),
        [`GET /api/v1/printers/${third.id}/status`]: pageStatus(third.id, { markers: [lowBlack] }),
      });
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Material" });
      expect(await within(section).findByText("1 printer reports material empty")).toBeVisible();
      expect(within(section).getByText("2 printers are running low")).toBeVisible();
    });

    it("says nothing about running low or empty while the toner is fine", async () => {
      mockApi(withPage(pageStatus(PAGE_PRINTER.id)));
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Material" });
      expect(await within(section).findByText("Black toner")).toBeVisible();
      expect(within(section).queryByText(/running low/)).toBeNull();
      expect(within(section).queryByText(/report material empty/)).toBeNull();
    });

    it("a stopped page printer needs attention, with the reason in words", async () => {
      const stopped = pageStatus(PAGE_PRINTER.id, {
        printer_state: "stopped",
        state_reasons: [{ keyword: "toner-empty", severity: "error", blocking: true }],
      });
      mockApi(withPage(stopped));
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Needs attention" });
      expect(await within(section).findByText("Stopped")).toBeVisible();
      expect(within(section).getByText("toner empty")).toBeVisible();
    });

    it("a printer that never answered shows 'No answer yet' under Material", async () => {
      mockApi(withPage(pageStatus(PAGE_PRINTER.id, { online: null, printer_state: null, markers: [], trays: [] })));
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Material" });
      expect(await within(section).findByText("No answer yet")).toBeVisible();
    });

    it("tape printers keep their material row", async () => {
      mockApi(withPage(pageStatus(PAGE_PRINTER.id)));
      await renderApp({ path: "/" });
      const section = await screen.findByRole("region", { name: "Material" });
      expect(await within(section).findByText("Blue")).toBeVisible();
    });
  });

  describe("Material block for a status nobody refreshes (#227)", () => {
    const material = async () => {
      const heading = await screen.findByRole("heading", { level: 2, name: "Material" });
      return heading.closest("section") as HTMLElement;
    };
    const stale = { online: null, stale: true, tape_loaded: null, tape_width_mm: null, tape_colour: null, last_probe_age_s: 12349795 };

    it("a stale tape printer says Status unknown with its age, not No tape loaded", async () => {
      mockApi({ ...base(), [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, stale) });
      await renderApp({ path: "/" });
      const block = await material();
      expect(await within(block).findByText("Status unknown")).toBeVisible();
      expect(within(block).getByText("Last status 142 days ago")).toBeVisible();
      expect(within(block).getByText("Tape not known")).toBeVisible();
      expect(within(block).getAllByText("No tape loaded")).toHaveLength(1); // only the second, polled printer
    });

    it("an unpolled tape printer says Not monitored", async () => {
      mockApi({
        ...base(),
        [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { online: null, polled: false, tape_loaded: null, tape_width_mm: null, tape_colour: null }),
      });
      await renderApp({ path: "/" });
      const block = await material();
      expect(await within(block).findByText("Not monitored")).toBeVisible();
      expect(within(block).getByText("Tape not known")).toBeVisible();
      expect(within(block).queryByText(/Last status/)).toBeNull();
    });

    it("a stale page printer says Supplies not known, not No answer yet", async () => {
      mockApi({
        "GET /api/v1/printers": [PAGE_PRINTER],
        [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStatus(PAGE_PRINTER.id, {
          online: null,
          stale: true,
          markers: null,
          trays: null,
          last_probe_age_s: 7200,
        }),
        "GET /api/v1/jobs": [],
      });
      await renderApp({ path: "/" });
      const block = await material();
      expect(await within(block).findByText("Status unknown")).toBeVisible();
      expect(within(block).getByText("Last status 2 hours ago")).toBeVisible();
      expect(within(block).getByText("Supplies not known")).toBeVisible();
      expect(within(block).queryByText("No answer yet")).toBeNull();
    });
  });
});
