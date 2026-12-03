// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "../../test-utils";
import { ADMIN_PRINTER, mockApi, PAGE_PRINTER, PRINTER_MODELS, PT_D600_MODEL, respond } from "../test-api";
import formSource from "./PrinterForm.tsx?raw";

afterEach(() => vi.unstubAllGlobals());
// Rendering the whole settings page and typing into the form takes several seconds in jsdom.
vi.setConfig({ testTimeout: 15_000 });

async function openAdd() {
  const mocked = mockApi({ "GET /api/v1/admin/printers": [], "GET /api/v1/printer-models": PRINTER_MODELS, "POST /api/v1/admin/printers": {} });
  await renderApp({ path: "/settings/printers" });
  await userEvent.click(await screen.findByRole("button", { name: "Add printer" }));
  return mocked;
}

const optionNames = () => screen.getAllByRole("option").map((o) => o.textContent);

describe("model choice in the printer form", () => {
  it("model select is filled from the api for the chosen backend", async () => {
    const { calls } = await openAdd();
    const model = await screen.findByRole("button", { name: /Model/ });
    // No model is chosen at first: the person picks one (the maintainer's decision for 1.8.0).
    expect(model).toHaveTextContent("Choose a model");
    await userEvent.click(model);
    expect(optionNames()).toEqual([
      "Brother PT-E550W (the hub prints tape up to 24 mm) — not tested",
      "Brother PT-P750W (the hub prints tape up to 24 mm)",
      "Brother PT-P900W (the hub prints tape up to 24 mm) — not tested",
    ]);
    await userEvent.click(screen.getByRole("option", { name: /PT-P900W/ }));

    await userEvent.click(screen.getByRole("button", { name: /Driver/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Brother QL" }));
    // Changing the driver clears the model again.
    await waitFor(() => expect(screen.getByRole("button", { name: /Model/ })).toHaveTextContent("Choose a model"));
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    expect(optionNames()).toEqual([
      "Brother QL-820NWB (the hub prints rolls up to 62 mm)",
      "Brother QL-1110NWB (the hub prints rolls up to 102 mm) — not tested",
    ]);
    await userEvent.click(screen.getByRole("option", { name: /QL-820NWB/ }));

    const form = screen.getByRole("form", { name: "Add a printer" });
    await userEvent.type(within(form).getByRole("textbox", { name: "Name" }), "Office roll");
    await userEvent.type(within(form).getByRole("textbox", { name: "Slug" }), "office-roll");
    await userEvent.type(within(form).getByRole("textbox", { name: "Host" }), "192.0.2.11");
    await userEvent.click(within(form).getByRole("button", { name: "Create printer" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const sent = JSON.parse(calls.filter((c) => c.method === "POST").at(-1)!.body!) as Record<string, unknown>;
    expect(sent).toMatchObject({ backend: "brother_ql", model: "QL-820NWB" });
    expect(calls.some((c) => c.path === "/api/v1/printer-models")).toBe(true);
  }, 40_000);

  it("starts with no model and does not save without one", async () => {
    // A tape printer has no probe that could fill the model in (only a page printer does), so the form needs the choice.
    const { calls } = mockApi({
      "GET /api/v1/admin/printers": [],
      "GET /api/v1/printer-models": [PT_D600_MODEL, ...PRINTER_MODELS],
      "POST /api/v1/admin/printers": {},
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Add printer" }));
    const form = await screen.findByRole("form", { name: "Add a printer" });
    expect(within(form).getByRole("button", { name: /Model/ })).toHaveTextContent("Choose a model");
    await userEvent.type(within(form).getByRole("textbox", { name: "Name" }), "Workshop");
    await userEvent.type(within(form).getByRole("textbox", { name: "Slug" }), "workshop");
    await userEvent.type(within(form).getByRole("textbox", { name: "Host" }), "192.0.2.11");
    await userEvent.click(within(form).getByRole("button", { name: "Create printer" }));
    expect(await within(form).findByText("Choose the printer's model.")).toBeVisible();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("lists the models alphabetically with numbers by value, whatever order the hub sends", async () => {
    const pt = PRINTER_MODELS.find((m) => m.model_id === "PT-P750W")!;
    const ql = PRINTER_MODELS.find((m) => m.model_id === "QL-820NWB")!;
    const models = [
      { ...pt, model_id: "PT-P1000" },
      PT_D600_MODEL,
      { ...pt, model_id: "PT-P900W" },
      pt,
      { ...ql, model_id: "QL-1110NWB" },
      { ...ql, model_id: "QL-810W" },
      ql,
    ];
    mockApi({ "GET /api/v1/admin/printers": [], "GET /api/v1/printer-models": models });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Add printer" }));
    await userEvent.click(await screen.findByRole("button", { name: /Model/ }));
    expect(optionNames().map((n) => /(PT|QL)-\w+/.exec(n ?? "")?.[0])).toEqual(["PT-D600", "PT-P750W", "PT-P900W", "PT-P1000"]);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: /Driver/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Brother QL" }));
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    expect(optionNames().map((n) => /QL-\w+/.exec(n ?? "")?.[0])).toEqual(["QL-810W", "QL-820NWB", "QL-1110NWB"]);
  });

  it("explains \"not tested\" under an untested model and links where to report (newcomer walkthrough)", async () => {
    await openAdd();
    const form = screen.getByRole("form", { name: "Add a printer" });
    await userEvent.click(screen.getByRole("button", { name: /Driver/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Brother QL" }));
    // No model is chosen yet: no note. A tested model carries none either.
    await waitFor(() => expect(screen.getByRole("button", { name: /Model/ })).toHaveTextContent("Choose a model"));
    expect(within(form).queryByText(/Nobody has printed on this model/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    await userEvent.click(screen.getByRole("option", { name: /QL-820NWB/ }));
    expect(within(form).queryByText(/Nobody has printed on this model/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    await userEvent.click(screen.getByRole("option", { name: /QL-1110NWB/ }));
    expect(
      await within(form).findByText(
        "Not tested: the hub drives this model like a tested one, but nobody has printed on it with the hub yet. Please report your first print, whether it works or not.",
      ),
    ).toBeVisible();
    expect(within(form).getByRole("link", { name: /Where to report it/ })).toHaveAttribute("href", "https://labelyard.app/install/printers/#models-marked-not-tested");
  });

  it("a model list that cannot be loaded says so, not that no model is chosen", async () => {
    const { calls } = mockApi({
      "GET /api/v1/admin/printers": [],
      "GET /api/v1/printer-models": () => respond(500, { detail: { error_code: "internal_error", error_message: "boom" } }),
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Add printer" }));
    const form = screen.getByRole("form", { name: "Add a printer" });
    // A 5xx is asked again twice (queryClient.ts) before the query fails.
    await within(form).findAllByText("The printer models could not be loaded.", undefined, { timeout: 8_000 });
    await userEvent.type(within(form).getByRole("textbox", { name: "Name" }), "Bench");
    await userEvent.type(within(form).getByRole("textbox", { name: "Slug" }), "bench-pt");
    await userEvent.type(within(form).getByRole("textbox", { name: "Host" }), "192.0.2.11");
    await userEvent.click(within(form).getByRole("button", { name: "Create printer" }));
    expect(within(form).queryByText("Choose the printer's model.")).toBeNull();
    expect(within(form).getAllByText("The printer models could not be loaded.").length).toBeGreaterThan(0);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("the edit form of a page printer does not ask for the model list", async () => {
    const { calls } = mockApi({ "GET /api/v1/admin/printers": [PAGE_PRINTER], "GET /api/v1/printer-models": PRINTER_MODELS });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: /^Edit / }));
    expect(await screen.findByRole("form", { name: /^Edit / })).toBeVisible();
    expect(calls.some((c) => c.path === "/api/v1/printer-models")).toBe(false);
  });

  it("the edit form of a tape printer asks for the model list (does the model have a half cutter?)", async () => {
    const { calls } = mockApi({ "GET /api/v1/admin/printers": [ADMIN_PRINTER], "GET /api/v1/printer-models": PRINTER_MODELS });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: /^Edit / }));
    expect(await screen.findByRole("form", { name: /^Edit / })).toBeVisible();
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/printer-models")).toBe(true));
  });

  it("no hard-coded model list in the form", () => {
    expect(formSource).not.toMatch(/\b(PT|QL)-[A-Z0-9]{3,}\b/);
    expect(formSource).not.toMatch(/\bMODELS\b/);
  });
});
