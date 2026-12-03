// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { ADMIN_PRINTER, KEY_ADMIN, KEY_KEPT, mockApi, PAGE_PRINTER, PRINTER_A, PRINTER_MODELS, PT_D600_MODEL, respond, settingsList, SHEET_TYPE } from "../test-api";

afterEach(() => vi.unstubAllGlobals());

const lastBody = (calls: { method: string; path: string; body: string | undefined }[], method: string, path: string) => {
  const call = [...calls].reverse().find((c) => c.method === method && c.path === path);
  return call?.body ? (JSON.parse(call.body) as Record<string, unknown>) : undefined;
};

// Each test boots the whole app; on a loaded runner (load average above 10) a test passed the limit. The per-test
// limit and the findBy window are widened for this file only, like the other whole-app test files.
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

describe("Settings", () => {
  it("tells a non-admin they need an admin key", async () => {
    mockApi({});
    await renderApp({ path: "/settings", session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { level: 1, name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("navigation", { name: "Settings sections" })).toBeNull();
  });

  it("offers the six sections and hides sheets and notifications", async () => {
    mockApi({ "GET /api/v1/settings": settingsList() });
    await renderApp({ path: "/settings" });
    const nav = await screen.findByRole("navigation", { name: "Settings sections" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "General",
      "Printers",
      "Integrations",
      "Access and keys",
      "Jobs",
      "System",
    ]);
    expect(within(nav).getByRole("link", { name: "Integrations" })).toHaveAttribute("href", "/settings/integrations");
  });

  it("General saves only what changed and refreshes the sidebar info", async () => {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "PUT /api/v1/settings": settingsList({ "general.display_name": { value: "Workshop Hub" } }),
    });
    const { queryClient } = await renderApp({ path: "/settings" });
    const name = await screen.findByRole("textbox", { name: "Display name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Workshop Hub");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({ values: { "general.display_name": "Workshop Hub" } }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(queryClient.getQueryState(["info"])?.isInvalidated).toBe(true);
    // The public URL is set by the container: read-only.
    expect(screen.getByRole("textbox", { name: "Public URL" })).toHaveAttribute("readonly");
  });

  it("Jobs offers retention only, no part size or half cut (D11)", async () => {
    mockApi({ "GET /api/v1/settings": settingsList() });
    await renderApp({ path: "/settings/jobs" });
    expect(await screen.findByRole("textbox", { name: "Keep finished jobs for (days)" })).toHaveValue("30");
    expect(screen.queryByText(/part size/i)).toBeNull();
    expect(screen.queryByText(/half cut/i)).toBeNull();
  });
});

describe("Integrations", () => {
  it("test connection sends unsaved values", async () => {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN],
      "POST /api/v1/settings/integrations/grocy/test": { ok: true, status: 200, detail: "Grocy 4.2 answered" },
    });
    await renderApp({ path: "/settings/integrations" });
    const grocy = await screen.findByRole("group", { name: "Grocy" });
    await userEvent.type(within(grocy).getByRole("textbox", { name: "Address the hub uses" }), "https://grocy.example.invalid");
    await userEvent.type(within(grocy).getByLabelText("API key"), "fake-key-for-tests");
    await userEvent.click(within(grocy).getByRole("button", { name: "Test connection" }));
    expect(await within(grocy).findByText("Works")).toBeVisible();
    expect(within(grocy).queryByText(/HTTP 200|Grocy 4.2 answered/)).toBeNull();
    expect(lastBody(calls, "POST", "/api/v1/settings/integrations/grocy/test")).toEqual({
      values: { "integrations.grocy.url": "https://grocy.example.invalid", "integrations.grocy.api_key": "fake-key-for-tests" },
    });
    // Nothing was saved by testing.
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("shows a failed test as a problem", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [],
      "POST /api/v1/settings/integrations/spoolman/test": { ok: false, status: null, detail: "connection refused" },
    });
    await renderApp({ path: "/settings/integrations" });
    const spoolman = await screen.findByRole("group", { name: "Spoolman" });
    await userEvent.click(within(spoolman).getByRole("button", { name: "Test connection" }));
    expect(await within(spoolman).findByText(/connection refused/)).toBeVisible();
    expect(within(spoolman).getByText("Failed")).toBeVisible();
  });

  it("a changed URL makes the saved secret required in the same save", async () => {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [],
      "PUT /api/v1/settings": settingsList(),
    });
    await renderApp({ path: "/settings/integrations" });
    const snipe = await screen.findByRole("group", { name: "Snipe-IT" });
    const save = within(snipe).getByRole("button", { name: "Save" });
    const url = within(snipe).getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(url);
    await userEvent.type(url, "https://other.example.invalid");
    expect(within(snipe).getByLabelText(/API key/)).toBeRequired();
    expect(save).toBeDisabled();
    await userEvent.type(within(snipe).getByLabelText(/API key/), "fake-key-for-tests");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() =>
      expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({
        values: { "integrations.snipeit.url": "https://other.example.invalid", "integrations.snipeit.api_key": "fake-key-for-tests" },
      }),
    );
  });

  it("explains a secret_required_for_new_url answer", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [],
      "PUT /api/v1/settings": () => respond(422, { detail: { error_code: "secret_required_for_new_url", error_message: "x", keys: [] } }),
    });
    await renderApp({ path: "/settings/integrations" });
    const grocy = await screen.findByRole("group", { name: "Grocy" });
    await userEvent.type(within(grocy).getByRole("textbox", { name: "Address the hub uses" }), "https://grocy.example.invalid");
    await userEvent.click(within(grocy).getByRole("button", { name: "Save" }));
    expect(await within(grocy).findByRole("alert")).toHaveTextContent(/enter the secret again/i);
  });

  it("lists the clients by their API keys, with scope and last use", async () => {
    mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT] });
    await renderApp({ path: "/settings/integrations" });
    const clients = await screen.findByRole("region", { name: "Clients" });
    expect(await within(clients).findByText("Kept")).toBeVisible();
    expect(within(clients).getByText("print")).toBeVisible();
    expect(within(clients).getByText("Never used")).toBeVisible();
    expect(within(clients).queryByText("First admin key")).toBeNull();
  });
});

// Several React Aria selects are opened per test (2-3 s each run); the 5 s default left no margin under coverage.
describe("Grocy labels", { timeout: 15_000 }, () => {
  const SPARE = { ...ADMIN_PRINTER, id: "44444444-4444-4444-8444-444444444444", name: "Spare tape", slug: "spare-tape", enabled: false };
  const routes = (over: Record<string, unknown> = {}) => ({
    "GET /api/v1/settings": settingsList(),
    "GET /api/v1/admin/api-keys": [],
    "GET /api/v1/admin/printers": [ADMIN_PRINTER, { ...PAGE_PRINTER, connection: { uri: "ipp://printer.example.invalid/ipp/print", tls_verify: true } }, SPARE],
    "GET /api/v1/sheet-types": [SHEET_TYPE, ARCHIVED_TYPE],
    ...over,
  });
  const ARCHIVED_TYPE = { ...SHEET_TYPE, key: "OLD-TYPE", vendor: "Old", product_codes: ["OLD-1"], archived_at: "2026-11-02T08:00:00Z" };
  const panel = () => screen.findByRole("group", { name: "Grocy labels" });

  it("the Grocy section shows the label switch, five layout selects, one default and five per-type printer selects", async () => {
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(within(grocy).getByRole("switch", { name: "Print Grocy's labels" })).not.toBeChecked();
    expect(within(grocy).getAllByRole("button", { name: /Layout$/ })).toHaveLength(5);
    expect(within(grocy).getAllByRole("button", { name: /Printer$/ })).toHaveLength(5);
    expect(within(grocy).getByRole("button", { name: /Default printer$/ })).toHaveTextContent("First enabled tape printer");
    for (const name of ["Product", "Stock entry", "Chore", "Battery", "Recipe"]) {
      expect(within(grocy).getByRole("group", { name })).toBeVisible();
    }
    expect(within(within(grocy).getByRole("group", { name: "Stock entry" })).getByRole("button", { name: /Layout$/ })).toHaveTextContent("QR code, code, title and detail");
    // Enabled printers only: a disabled one is not a target.
    await userEvent.click(within(grocy).getByRole("button", { name: /Default printer$/ }));
    const options = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(options).toEqual(["First enabled tape printer", PRINTER_A.name, PAGE_PRINTER.name]);
  });

  it("page printers are offered under their own group", async () => {
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await userEvent.click(within(grocy).getByRole("button", { name: /Default printer$/ }));
    const tape = await screen.findByRole("group", { name: "Tape printers" });
    const page = screen.getByRole("group", { name: "Page printers" });
    expect(within(tape).getAllByRole("option").map((o) => o.textContent)).toEqual([PRINTER_A.name]);
    expect(within(page).getAllByRole("option").map((o) => o.textContent)).toEqual([PAGE_PRINTER.name]);
  });

  it("a page printer shows the sheet type select with active types only", async () => {
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(within(grocy).queryByRole("button", { name: /Sheet type$/ })).toBeNull();
    await userEvent.click(within(grocy).getByRole("button", { name: /Default printer$/ }));
    await userEvent.click(await screen.findByRole("option", { name: PAGE_PRINTER.name }));
    const sheetType = await within(grocy).findByRole("button", { name: /Sheet type$/ });
    await userEvent.click(sheetType);
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(1);
    expect(options[0]).toHaveTextContent("Example Labels L4736REV-25");
    expect(options[0]).toHaveTextContent(SHEET_TYPE.key);
    await userEvent.click(options[0]!);
    expect(sheetType).toHaveTextContent("Example Labels L4736REV-25");
    expect(sheetType).not.toHaveTextContent(`L4736REV-25${SHEET_TYPE.key}`);
  });

  it("no types empty state links to the catalog (#335)", async () => {
    mockApi(routes({ "GET /api/v1/sheet-types": [] }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(within(grocy).queryByText(/No sheet types are installed yet\./)).toBeNull(); // tape printer: no type needed
    await userEvent.click(within(grocy).getByRole("button", { name: /Default printer$/ }));
    await userEvent.click(await screen.findByRole("option", { name: PAGE_PRINTER.name }));
    expect(await within(grocy).findByText(/No sheet types are installed yet\./)).toBeVisible();
    const link = within(grocy).getByRole("link", { name: "Add one from the catalog in the sheet archive" });
    expect(link).toHaveAttribute("href", "/sheets/archive");
  });

  it("save is disabled until a sheet type is chosen", async () => {
    const { calls } = mockApi(routes({ "PUT /api/v1/settings": settingsList() }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    const battery = within(grocy).getByRole("group", { name: "Battery" });
    await userEvent.click(within(battery).getByRole("button", { name: /Printer$/ }));
    await userEvent.click(await screen.findByRole("option", { name: PAGE_PRINTER.name }));
    const save = within(grocy).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    expect(within(battery).getByText("Choose a sheet type for this page printer.")).toBeVisible();
    await userEvent.click(within(battery).getByRole("button", { name: /Sheet type$/ }));
    await userEvent.click(await screen.findByRole("option", { name: new RegExp(SHEET_TYPE.key) }));
    expect(save).toBeEnabled();
    expect(within(battery).queryByText("Choose a sheet type for this page printer.")).toBeNull();
    await userEvent.click(save);
    await waitFor(() =>
      expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({
        values: {
          "integrations.grocy.label.battery.printer": PAGE_PRINTER.slug,
          "integrations.grocy.label.battery.sheet_type": SHEET_TYPE.key,
        },
      }),
    );
  });

  it('"Same as default" hides the sheet type', async () => {
    const { calls } = mockApi(
      routes({
        "GET /api/v1/settings": settingsList({
          "integrations.grocy.label.battery.printer": { value: PAGE_PRINTER.slug, is_set: true },
          "integrations.grocy.label.battery.sheet_type": { value: SHEET_TYPE.key, is_set: true },
        }),
        "PUT /api/v1/settings": settingsList(),
      }),
    );
    await renderApp({ path: "/settings/integrations" });
    const battery = within(await panel()).getByRole("group", { name: "Battery" });
    expect(await within(battery).findByRole("button", { name: /Sheet type$/ })).toBeVisible();
    await userEvent.click(within(battery).getByRole("button", { name: /Printer$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Same as default" }));
    expect(within(battery).queryByRole("button", { name: /Sheet type$/ })).toBeNull();
    await userEvent.click(within(await panel()).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({
        values: { "integrations.grocy.label.battery.printer": "", "integrations.grocy.label.battery.sheet_type": "" },
      }),
    );
  });

  it("an archived stored sheet type shows the warning", async () => {
    mockApi(
      routes({
        "GET /api/v1/settings": settingsList({
          "integrations.grocy.label.printer": { value: PAGE_PRINTER.slug, is_set: true },
          "integrations.grocy.label.sheet_type": { value: ARCHIVED_TYPE.key, is_set: true },
        }),
      }),
    );
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(await within(grocy).findByText("This sheet type is archived or no longer exists. Grocy labels for it are refused.")).toBeVisible();
    const field = within(grocy).getByRole("button", { name: /Sheet type$/ });
    expect(field).toHaveTextContent(ARCHIVED_TYPE.key);
    // The warning is tied to the field, so a screen reader announces it with the field.
    expect(field).toHaveAccessibleDescription(/archived or no longer exists/);
  });

  it("saving sends only changed label keys", async () => {
    const { calls } = mockApi(routes({ "PUT /api/v1/settings": settingsList({ "integrations.grocy.label.enabled": { value: true } }) }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    const save = within(grocy).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.click(within(grocy).getByRole("switch", { name: "Print Grocy's labels" }));
    const stock = within(grocy).getByRole("group", { name: "Stock entry" });
    await userEvent.click(within(stock).getByRole("button", { name: /Layout$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "QR code only" }));
    await userEvent.click(within(stock).getByRole("button", { name: /Printer$/ }));
    await userEvent.click(await screen.findByRole("option", { name: PRINTER_A.name }));
    await userEvent.click(save);
    await waitFor(() =>
      expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({
        values: {
          "integrations.grocy.label.enabled": true,
          "integrations.grocy.label.stock_entry.content_type": "qr_only",
          "integrations.grocy.label.stock_entry.printer": PRINTER_A.slug,
        },
      }),
    );
    expect(await within(grocy).findByText("Saved")).toBeVisible();
  });

  it('a per-type printer left empty saves "" and shows "Same as default"', async () => {
    const { calls } = mockApi(
      routes({
        "GET /api/v1/settings": settingsList({ "integrations.grocy.label.chore.printer": { value: PRINTER_A.slug, is_set: true } }),
        "PUT /api/v1/settings": settingsList(),
      }),
    );
    await renderApp({ path: "/settings/integrations" });
    const chore = within(await panel()).getByRole("group", { name: "Chore" });
    const printer = within(chore).getByRole("button", { name: /Printer$/ });
    await waitFor(() => expect(printer).toHaveTextContent(PRINTER_A.name));
    await userEvent.click(printer);
    await userEvent.click(await screen.findByRole("option", { name: "Same as default" }));
    expect(printer).toHaveTextContent("Same as default");
    await userEvent.click(within(await panel()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({ values: { "integrations.grocy.label.chore.printer": "" } }));
  });

  it("keeps a saved printer that can no longer take labels visible", async () => {
    mockApi(routes({ "GET /api/v1/settings": settingsList({ "integrations.grocy.label.printer": { value: SPARE.slug, is_set: true } }) }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await waitFor(() => expect(within(grocy).getByRole("button", { name: /Default printer$/ })).toHaveTextContent(`${SPARE.slug} (not available)`));
  });

  it("warns that Grocy cannot reach a localhost public URL (newcomer walkthrough)", async () => {
    mockApi(routes({ "GET /api/v1/settings": settingsList({ "general.public_url": { value: "http://localhost:8000", is_set: true, locked: true } }) }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(
      within(grocy).getByText(
        "This address points to the hub's own machine (localhost), which Grocy's server cannot reach. Replace the part before /api/v1/ with an address Grocy reaches: the hub's address in your network, or its container name when both run in the same Docker network.",
      ),
    ).toBeVisible();
  });

  it("has no localhost warning for a public URL Grocy can reach", async () => {
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(within(grocy).queryByText(/points to the hub's own machine/)).toBeNull();
  });

  it("the copy button copies the block", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    const block = within(grocy).getByLabelText("Lines for Grocy's config.php");
    expect(block).toHaveTextContent("Setting('LABEL_PRINTER_WEBHOOK', 'https://hub.example.invalid/api/v1/webhook/grocy/label?token=<print-key>');");
    await userEvent.click(within(grocy).getByRole("button", { name: "Copy lines" }));
    expect(writeText).toHaveBeenCalledWith(
      [
        "Setting('FEATURE_FLAG_LABEL_PRINTER', true);",
        "Setting('LABEL_PRINTER_WEBHOOK', 'https://hub.example.invalid/api/v1/webhook/grocy/label?token=<print-key>');",
        "Setting('LABEL_PRINTER_RUN_SERVER', true);",
        "Setting('LABEL_PRINTER_HOOK_JSON', true);",
      ].join("\n"),
    );
    expect(await within(grocy).findByText("Copied")).toBeVisible();
  });

  it("says so when the block cannot be copied", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) }, configurable: true });
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await userEvent.click(within(grocy).getByRole("button", { name: "Copy lines" }));
    expect(await within(grocy).findByText(/Copy failed/)).toBeVisible();
  });

  it("a failed save shows the server error", async () => {
    mockApi(routes({ "PUT /api/v1/settings": respond(422, { detail: "integrations.grocy.label.printer: not a printer", code: "validation_error" }) }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await userEvent.click(within(grocy).getByRole("switch", { name: "Print Grocy's labels" }));
    await userEvent.click(within(grocy).getByRole("button", { name: "Save" }));
    expect(await within(grocy).findByRole("alert")).toHaveTextContent("integrations.grocy.label.printer: not a printer");
    expect(within(grocy).queryByText("Saved")).toBeNull();
    // Nothing is lost: the edit is still there and can be saved again.
    expect(within(grocy).getByRole("switch", { name: "Print Grocy's labels" })).toBeChecked();
    expect(within(grocy).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("an edit made while a save is on its way survives that save", async () => {
    let answer: (value: unknown) => void = () => {};
    const { calls } = mockApi(
      routes({
        "PUT /api/v1/settings": () =>
          new Promise((resolve) => {
            answer = resolve;
          }),
      }),
    );
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await userEvent.click(within(grocy).getByRole("switch", { name: "Print Grocy's labels" }));
    await userEvent.click(within(grocy).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({ values: { "integrations.grocy.label.enabled": true } }));
    // The save has not answered yet; the person goes on editing.
    const chore = within(grocy).getByRole("group", { name: "Chore" });
    await userEvent.click(within(chore).getByRole("button", { name: /Layout$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "QR code only" }));
    answer(settingsList({ "integrations.grocy.label.enabled": { value: true } }));
    expect(await within(grocy).findByText("Saved")).toBeVisible();
    expect(within(chore).getByRole("button", { name: /Layout$/ })).toHaveTextContent("QR code only");
    expect(within(grocy).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("a saved printer is shown by its slug, not as unavailable, when the printers cannot be loaded", async () => {
    mockApi(
      routes({
        "GET /api/v1/settings": settingsList({ "integrations.grocy.label.printer": { value: PRINTER_A.slug, is_set: true } }),
        "GET /api/v1/admin/printers": respond(500, { detail: "boom" }),
      }),
    );
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    // While the list loads (a 5xx is asked again twice) the slug is shown as it is.
    expect(within(grocy).getByRole("button", { name: /Default printer$/ })).toHaveTextContent(PRINTER_A.slug);
    expect(
      await within(grocy).findByText("The printers could not be loaded. A saved printer is shown by its short name.", undefined, { timeout: 10_000 }),
    ).toBeVisible();
    const target = within(grocy).getByRole("button", { name: /Default printer$/ });
    expect(target).toHaveTextContent(PRINTER_A.slug);
    expect(target).not.toHaveTextContent("not available");
  });

  it("a save the server cannot be reached for says so", async () => {
    mockApi(routes({ "PUT /api/v1/settings": () => Promise.reject(new TypeError("Failed to fetch")) }));
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    await userEvent.click(within(grocy).getByRole("switch", { name: "Print Grocy's labels" }));
    await userEvent.click(within(grocy).getByRole("button", { name: "Save" }));
    expect(await within(grocy).findByRole("alert")).toBeVisible();
  });

  it("the warning names the Grocy user exposure and links to the keys", async () => {
    mockApi(routes());
    await renderApp({ path: "/settings/integrations" });
    const grocy = await panel();
    expect(
      within(grocy).getByText(
        "Use a key with the print scope, restricted to the label printer. Grocy writes the address with the key to its own log, and shows it to the Grocy user when the hub refuses a label or does not answer within 2 seconds.",
      ),
    ).toBeVisible();
    expect(within(grocy).getByRole("link", { name: "Access and keys" })).toHaveAttribute("href", "/settings/access");
  });
});

describe("Printers", () => {
  it("create then disable a printer", async () => {
    let printers = [ADMIN_PRINTER];
    const { calls } = mockApi({
      "GET /api/v1/admin/printers": () => printers,
      "GET /api/v1/printer-models": PRINTER_MODELS,
      "POST /api/v1/admin/printers": (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        const created = { ...ADMIN_PRINTER, ...body, id: "33333333-3333-4333-8333-333333333333" };
        printers = [...printers, created as typeof ADMIN_PRINTER];
        return created;
      },
      "POST /api/v1/admin/printers/office-ql/disable": () => {
        printers = printers.map((p) => (p.slug === "office-ql" ? { ...p, enabled: false } : p));
        return printers[1];
      },
    });
    await renderApp({ path: "/settings/printers" });
    expect(await screen.findByText(PRINTER_A.name)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add printer" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Office QL-820NWB");
    await userEvent.type(screen.getByRole("textbox", { name: "Slug" }), "office-ql");
    await userEvent.type(screen.getByRole("textbox", { name: "Host" }), "192.0.2.11");
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    await userEvent.click(await screen.findByRole("option", { name: /PT-P750W/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create printer" }));
    await waitFor(() => expect(lastBody(calls, "POST", "/api/v1/admin/printers")).toMatchObject({
      name: "Office QL-820NWB",
      slug: "office-ql",
      backend: "ptouch",
      model: "PT-P750W", // chosen in the form from GET /api/v1/printer-models (#413)
      connection: { host: "192.0.2.11", port: 9100 },
      cut_defaults: { half_cut: false },
      enabled: true,
    }));
    const row = (await screen.findByText("Office QL-820NWB")).closest("li") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Disable Office QL-820NWB" }));
    expect(await within(row).findByText("Disabled")).toBeVisible();
    expect(within(row).getByRole("button", { name: "Enable Office QL-820NWB" })).toBeVisible();
  });

  it("editing keeps slug and model fixed and sends the half cut default", async () => {
    const { calls } = mockApi({
      "GET /api/v1/admin/printers": [ADMIN_PRINTER],
      "PUT /api/v1/admin/printers/workshop-pt": ADMIN_PRINTER,
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Edit Workshop PT-P750W" }));
    expect(screen.queryByRole("textbox", { name: "Slug" })).toBeNull();
    await userEvent.click(screen.getByRole("switch", { name: "Half cut by default" }));
    await userEvent.click(screen.getByRole("button", { name: "Save printer" }));
    await waitFor(() =>
      expect(lastBody(calls, "PUT", "/api/v1/admin/printers/workshop-pt")).toMatchObject({
        cut_defaults: { half_cut: true },
        connection: { host: "192.0.2.10", port: 9100, snmp: { discover: false } },
      }),
    );
  });

  it("offers no half cut default for a model without a half cutter (PT-D600)", async () => {
    const d600 = { ...ADMIN_PRINTER, model: "PT-D600", cut_defaults: { half_cut: true } };
    const { calls } = mockApi({
      "GET /api/v1/admin/printers": [d600],
      "GET /api/v1/printer-models": [...PRINTER_MODELS, PT_D600_MODEL],
      "PUT /api/v1/admin/printers/workshop-pt": d600,
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: /^Edit / }));
    await screen.findByText("Queue timeout (seconds)");
    await waitFor(() => expect(screen.queryByRole("switch", { name: "Half cut by default" })).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Save printer" }));
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/admin/printers/workshop-pt")).toBeDefined());
    // The stored `true` is not sent back for a printer that cannot cut halfway.
    expect(lastBody(calls, "PUT", "/api/v1/admin/printers/workshop-pt")).not.toHaveProperty("cut_defaults");
  });

  it("keeps the half cut default for a model that has a half cutter", async () => {
    mockApi({
      "GET /api/v1/admin/printers": [ADMIN_PRINTER],
      "GET /api/v1/printer-models": PRINTER_MODELS,
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Edit Workshop PT-P750W" }));
    expect(await screen.findByRole("switch", { name: "Half cut by default" })).toBeVisible();
  });

  it("shows why buttons are disabled while waiting, on the waiting printer's row only", async () => {
    const second = { ...ADMIN_PRINTER, id: "33333333-3333-4333-8333-333333333333", slug: "office-ql", name: "Office QL-820NWB" };
    mockApi({
      "GET /api/v1/admin/printers": [ADMIN_PRINTER, second],
      // The hub answers a disable only after the printer's current job is done: this one does not answer.
      "POST /api/v1/admin/printers/workshop-pt/disable": () => new Promise(() => undefined),
    });
    await renderApp({ path: "/settings/printers" });
    const rowOf = async (name: string) => (await screen.findByText(name)).closest("li") as HTMLElement;
    const waitingRow = await rowOf(ADMIN_PRINTER.name);
    const otherRow = await rowOf(second.name);
    expect(within(waitingRow).queryByText("Waiting for the current job to finish…")).toBeNull();
    await userEvent.click(within(waitingRow).getByRole("button", { name: `Disable ${ADMIN_PRINTER.name}` }));
    const why = await within(waitingRow).findByText("Waiting for the current job to finish…");
    const button = within(waitingRow).getByRole("button", { name: `Disable ${ADMIN_PRINTER.name}` });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription("Waiting for the current job to finish…");
    expect(why).toBeVisible();
    // The lock is per printer: the other row has no note and keeps its buttons.
    expect(within(otherRow).queryByText("Waiting for the current job to finish…")).toBeNull();
    expect(within(otherRow).getByRole("button", { name: `Disable ${second.name}` })).toBeEnabled();
    expect(within(otherRow).getByRole("button", { name: `Edit ${second.name}` })).toBeEnabled();
  });

  it("a save that waits shows the same note on its own row", async () => {
    const second = { ...ADMIN_PRINTER, id: "33333333-3333-4333-8333-333333333333", slug: "office-ql", name: "Office QL-820NWB" };
    mockApi({
      "GET /api/v1/admin/printers": [ADMIN_PRINTER, second],
      "PUT /api/v1/admin/printers/workshop-pt": () => new Promise(() => undefined),
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: `Edit ${ADMIN_PRINTER.name}` }));
    await userEvent.click(screen.getByRole("button", { name: "Save printer" }));
    const row = (await screen.findAllByText(ADMIN_PRINTER.name)).map((el) => el.closest("li")).find((li) => li !== null) as HTMLElement;
    expect(await within(row).findByText("Waiting for the current job to finish…")).toBeVisible();
    expect(within(row).getByRole("button", { name: `Disable ${ADMIN_PRINTER.name}` })).toBeDisabled();
    const other = (await screen.findByText(second.name)).closest("li") as HTMLElement;
    expect(within(other).queryByText("Waiting for the current job to finish…")).toBeNull();
    expect(within(other).getByRole("button", { name: `Disable ${second.name}` })).toBeEnabled();
  });

  it("explains an unusable stored connection in the app's words, never with the server's text and its id", async () => {
    mockApi({
      "GET /api/v1/admin/printers": [ADMIN_PRINTER],
      "PUT /api/v1/admin/printers/workshop-pt": () =>
        respond(409, { detail: { error_code: "stored_connection_invalid", error_message: "The stored connection of printer 11111111-1111-4111-8111-111111111111 is not valid" } }),
    });
    await renderApp({ path: "/settings/printers", language: "de" });
    await userEvent.click(await screen.findByRole("button", { name: `Workshop PT-P750W bearbeiten` }));
    await userEvent.click(screen.getByRole("button", { name: "Drucker speichern" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Die für diesen Drucker gespeicherte Adresse ist nicht gültig. Gib die Adresse erneut ein und speichere.");
    expect(alert).not.toHaveTextContent("11111111");
  });

  it("explains a duplicate slug", async () => {
    mockApi({
      "GET /api/v1/admin/printers": [],
      "GET /api/v1/printer-models": PRINTER_MODELS,
      "POST /api/v1/admin/printers": () => respond(409, { detail: { error_code: "duplicate_slug", error_message: "taken" } }),
    });
    await renderApp({ path: "/settings/printers" });
    await userEvent.click(await screen.findByRole("button", { name: "Add printer" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Office");
    await userEvent.type(screen.getByRole("textbox", { name: "Slug" }), "office-ql");
    await userEvent.type(screen.getByRole("textbox", { name: "Host" }), "192.0.2.11");
    await userEvent.click(screen.getByRole("button", { name: /Model/ }));
    await userEvent.click(await screen.findByRole("option", { name: /PT-P750W/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create printer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/slug is already used/i);
  });
});

describe("AccessKeys", () => {
  it("new key shown once and gone after closing", async () => {
    let keys = [KEY_ADMIN];
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": () => keys,
      "POST /api/v1/admin/api-keys": () => {
        keys = [...keys, KEY_KEPT];
        return { key_id: KEY_KEPT.id, name: "Kept", plaintext: "lph_fake-plaintext-for-tests", prefix: "lph_kept", scopes: ["print"] };
      },
    });
    await renderApp({ path: "/settings/access" });
    await userEvent.type(await screen.findByRole("textbox", { name: "Key name" }), "Kept");
    await userEvent.click(screen.getByRole("checkbox", { name: "print" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "read" }));
    await userEvent.click(screen.getByRole("button", { name: "Create key" }));
    const dialog = await screen.findByRole("dialog", { name: "Your new key" });
    expect(within(dialog).getByLabelText("Key")).toHaveValue("lph_fake-plaintext-for-tests");
    expect(lastBody(calls, "POST", "/api/v1/admin/api-keys")).toMatchObject({ name: "Kept", scopes: ["print"] });
    await userEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.innerHTML).not.toContain("lph_fake-plaintext-for-tests");
    // The list shows the prefix only.
    expect(await screen.findByText("lph_kept…")).toBeVisible();
  });

  it("an admin key with a stored printer list shows it as ignored", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [{ ...KEY_ADMIN, allowed_printer_ids: [PRINTER_A.id] }, { ...KEY_KEPT, allowed_printer_ids: [PRINTER_A.id] }],
    });
    await renderApp({ path: "/settings/access" });
    const adminRow = (await screen.findByText("First admin key")).closest("li") as HTMLElement;
    expect(within(adminRow).getByText(/Ignored for admin keys/)).toBeVisible();
    // A print key keeps its restriction, so nothing is marked as ignored on its row.
    const printRow = screen.getByText("Kept").closest("li") as HTMLElement;
    expect(within(printRow).queryByText(/Ignored for admin keys/)).toBeNull();
  });

  it("an admin key without a stored printer list shows no ignored note", async () => {
    mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [KEY_ADMIN] });
    await renderApp({ path: "/settings/access" });
    await screen.findByText("First admin key");
    expect(screen.queryByText(/Ignored for admin keys/)).toBeNull();
  });

  it("with the admin scope the printer choice is fixed on all printers and nothing is sent", async () => {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [],
      "GET /api/v1/admin/printers": [ADMIN_PRINTER],
      "POST /api/v1/admin/api-keys": () => ({ key_id: KEY_ADMIN.id, name: "Boss", plaintext: "lph_fake-plaintext-for-tests", prefix: "lph_boss", scopes: ["admin"] }),
    });
    await renderApp({ path: "/settings/access" });
    const form = (await screen.findByRole("form", { name: "Create an API key" })) as HTMLElement;
    await userEvent.click(within(form).getByRole("radio", { name: "Only these printers" }));
    await userEvent.click(within(form).getByRole("checkbox", { name: "admin" }));
    expect(within(form).getByRole("radio", { name: "All printers" })).toBeChecked();
    expect(within(form).getByRole("radio", { name: "Only these printers" })).toBeDisabled();
    expect(within(form).getByText("An admin key always acts on every printer.")).toBeVisible();
    expect(within(form).queryByRole("checkbox", { name: ADMIN_PRINTER.name })).toBeNull();
    await userEvent.type(within(form).getByRole("textbox", { name: "Key name" }), "Boss");
    await userEvent.click(within(form).getByRole("button", { name: "Create key" }));
    await screen.findByRole("dialog", { name: "Your new key" });
    expect(lastBody(calls, "POST", "/api/v1/admin/api-keys")).not.toHaveProperty("allowed_printer_ids");
  });

  describe("limit a key to printers (newcomer walkthrough)", () => {
    const OTHER = { ...ADMIN_PRINTER, id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc", name: "Kitchen QL", slug: "kitchen-ql" };
    const routes = (extra: Record<string, unknown> = {}) => ({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT],
      "GET /api/v1/admin/printers": [ADMIN_PRINTER, OTHER],
      "POST /api/v1/admin/api-keys": () => ({ key_id: KEY_KEPT.id, name: "grocy-labels", plaintext: "lph_fake-plaintext-for-tests", prefix: "lph_groc", scopes: ["print"] }),
      ...extra,
    });

    it("creates a print key that only prints on the ticked printers", async () => {
      const { calls } = mockApi(routes());
      await renderApp({ path: "/settings/access" });
      const form = (await screen.findByRole("form", { name: "Create an API key" })) as HTMLElement;
      await userEvent.type(within(form).getByRole("textbox", { name: "Key name" }), "grocy-labels");
      await userEvent.click(within(form).getByRole("checkbox", { name: "print" }));
      expect(within(form).getByRole("radio", { name: "All printers" })).toBeChecked();
      await userEvent.click(within(form).getByRole("radio", { name: "Only these printers" }));
      expect(within(form).getByText("The key can print only on the printers you tick. Grocy's label key should be limited to the printer of its labels.")).toBeVisible();
      await userEvent.click(await within(form).findByRole("checkbox", { name: "Kitchen QL" }));
      await userEvent.click(within(form).getByRole("button", { name: "Create key" }));
      await screen.findByRole("dialog", { name: "Your new key" });
      expect(lastBody(calls, "POST", "/api/v1/admin/api-keys")).toEqual({ name: "grocy-labels", scopes: ["read", "print"], allowed_printer_ids: [OTHER.id] });
    });

    it("does not create a key limited to no printer", async () => {
      mockApi(routes());
      await renderApp({ path: "/settings/access" });
      const form = (await screen.findByRole("form", { name: "Create an API key" })) as HTMLElement;
      await userEvent.type(within(form).getByRole("textbox", { name: "Key name" }), "grocy-labels");
      await userEvent.click(within(form).getByRole("radio", { name: "Only these printers" }));
      expect(within(form).getByRole("button", { name: "Create key" })).toBeDisabled();
      expect(within(form).getByText("Tick at least one printer.")).toBeVisible();
    });

    it("each row says which printers the key reaches; only keys below admin can change it", async () => {
      mockApi(routes({ "GET /api/v1/admin/api-keys": [KEY_ADMIN, { ...KEY_KEPT, allowed_printer_ids: [OTHER.id] }] }));
      await renderApp({ path: "/settings/access" });
      const kept = (await screen.findByText("Kept")).closest("li") as HTMLElement;
      expect(await within(kept).findByText(/Only Kitchen QL/)).toBeVisible();
      expect(within(kept).getByRole("button", { name: "Printers for Kept" })).toBeVisible();
      const admin = screen.getByText("First admin key").closest("li") as HTMLElement;
      expect(within(admin).getByText(/All printers/)).toBeVisible();
      expect(within(admin).queryByRole("button", { name: /Printers for/ })).toBeNull();
    });

    it("changes the printers of a key in place", async () => {
      const { calls } = mockApi(routes({ "PATCH /api/v1/admin/api-keys/bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb": () => ({ ...KEY_KEPT, allowed_printer_ids: [ADMIN_PRINTER.id] }) }));
      await renderApp({ path: "/settings/access" });
      const kept = (await screen.findByText("Kept")).closest("li") as HTMLElement;
      await userEvent.click(within(kept).getByRole("button", { name: "Printers for Kept" }));
      await userEvent.click(within(kept).getByRole("radio", { name: "Only these printers" }));
      await userEvent.click(await within(kept).findByRole("checkbox", { name: ADMIN_PRINTER.name }));
      await userEvent.click(within(kept).getByRole("button", { name: "Save printers" }));
      await waitFor(() => expect(lastBody(calls, "PATCH", `/api/v1/admin/api-keys/${KEY_KEPT.id}`)).toEqual({ allowed_printer_ids: [ADMIN_PRINTER.id] }));
      await waitFor(() => expect(within(kept).queryByRole("button", { name: "Save printers" })).toBeNull());
    });

    it("a key that only lists a deleted printer shows the warning and cannot be saved as it is", async () => {
      mockApi(routes({ "GET /api/v1/admin/api-keys": [KEY_ADMIN, { ...KEY_KEPT, allowed_printer_ids: ["deleted-printer-id"] }] }));
      await renderApp({ path: "/settings/access" });
      const kept = (await screen.findByText("Kept")).closest("li") as HTMLElement;
      await userEvent.click(within(kept).getByRole("button", { name: "Printers for Kept" }));
      expect(await within(kept).findByText("Tick at least one printer.")).toBeVisible();
      expect(within(kept).getByRole("button", { name: "Save printers" })).toBeDisabled();
    });

    it("cancelling sends nothing", async () => {
      const { calls } = mockApi(routes());
      await renderApp({ path: "/settings/access" });
      const kept = (await screen.findByText("Kept")).closest("li") as HTMLElement;
      await userEvent.click(within(kept).getByRole("button", { name: "Printers for Kept" }));
      await userEvent.click(within(kept).getByRole("button", { name: "Cancel" }));
      expect(calls.some((c) => c.method === "PATCH")).toBe(false);
      expect(within(kept).getByRole("button", { name: "Printers for Kept" })).toBeVisible();
    });
  });

  it("revokes a key after a confirmation", async () => {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT],
      [`DELETE /api/v1/admin/api-keys/${KEY_KEPT.id}`]: null,
    });
    await renderApp({ path: "/settings/access" });
    await userEvent.click(await screen.findByRole("button", { name: "Revoke Kept" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke key" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("shows the SSO state read-only and the webhook key as a secret", async () => {
    mockApi({ "GET /api/v1/settings": settingsList({ "access.webhook_api_key": { is_set: true } }), "GET /api/v1/admin/api-keys": [KEY_ADMIN] });
    await renderApp({ path: "/settings/access", info: { auth: { sso_configured: true, bootstrap_open: false, first_run: false } } });
    expect(await screen.findByText(/Sign-in through a reverse proxy is configured/)).toBeVisible();
    expect(screen.getByLabelText("Webhook key")).toHaveValue("");
    // Grocy's stock-change webhook sends the same key as Spoolman's (newcomer walkthrough).
    expect(screen.getByText("Spoolman and Grocy send this key with their webhooks. At least 32 characters.")).toBeVisible();
  });

  it("warns that a short webhook key is rejected before sending", async () => {
    const { calls } = mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [] });
    await renderApp({ path: "/settings/access" });
    await userEvent.type(await screen.findByLabelText("Webhook key"), "short");
    expect(screen.getByText(/at least 32 characters/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Save webhook key" })).toBeDisabled();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });
});

describe("System", () => {
  it("shows version, health, readiness, the export link, the logs and the API docs", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /healthz": { status: "ok", version: "1.2.3", revision: "abc", build_date: "2026-11-01", repository: "r", sse_active_subscribers: 2 },
      "GET /readiness": { status: "degraded", checks: { database: { status: "ok" }, snmp: { status: "stale", detail: "no probe yet" } }, version: "1.2.3", revision: "abc" },
      "GET /api/v1/system/logs": [
        { ts: "2026-11-04T10:00:00Z", level: "WARNING", logger: "app.queue", message: "retry scheduled" },
        { ts: "2026-11-04T10:05:00Z", level: "ERROR", logger: "app.probe", message: "probe failed" },
      ],
    });
    await renderApp({ path: "/settings/system" });
    expect(await screen.findByText("0.0.0-test")).toBeVisible();
    expect(await screen.findByText("Healthy")).toBeVisible();
    expect(await screen.findByText("Degraded")).toBeVisible();
    expect(screen.getByRole("link", { name: "Download settings" })).toHaveAttribute("href", "/api/v1/settings/export");
    expect(screen.getByRole("link", { name: "API documentation" })).toHaveAttribute("href", "/docs");
    const rows = within(await screen.findByRole("table", { name: "Recent warnings and errors" })).getAllByRole("row");
    // Newest first, after the header row.
    expect(rows[1]).toHaveTextContent("probe failed");
    expect(rows[2]).toHaveTextContent("retry scheduled");
  });

  it("says so when there is nothing to report", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /healthz": { status: "ok", version: "1", revision: "r", build_date: "d", repository: "r", sse_active_subscribers: 0 },
      "GET /readiness": { status: "ready", checks: {}, version: "1", revision: "r" },
      "GET /api/v1/system/logs": [],
    });
    await renderApp({ path: "/settings/system" });
    expect(await screen.findByText("No warnings or errors recorded.")).toBeVisible();
  });
});

describe("fix round 1", () => {
  const created = { key_id: KEY_KEPT.id, name: "Kept", plaintext: "lph_fake-plaintext-for-tests", prefix: "lph_kept", scopes: ["print"] };
  const createKey = async (view: Awaited<ReturnType<typeof renderApp>>) => {
    await userEvent.type(await screen.findByRole("textbox", { name: "Key name" }), "Kept");
    await userEvent.click(screen.getByRole("button", { name: "Create key" }));
    return view;
  };

  it("the new-key dialog survives Escape and only closes with Done", async () => {
    mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [KEY_ADMIN], "POST /api/v1/admin/api-keys": created });
    await renderApp({ path: "/settings/access" });
    await createKey({} as never);
    const dialog = await screen.findByRole("dialog", { name: "Your new key" });
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "Your new key" })).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a generated webhook key disappears from the page once saved", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [],
      "PUT /api/v1/settings": settingsList({ "access.webhook_api_key": { is_set: true } }),
    });
    await renderApp({ path: "/settings/access" });
    await userEvent.click(await screen.findByRole("button", { name: "Generate a key" }));
    expect(screen.getByText(/Copy it now/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Save webhook key" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(screen.queryByText(/Copy it now/)).toBeNull();
    expect(screen.queryByText(/^[0-9a-f]{48}$/)).toBeNull();
  });

  it("the integration card takes its state from /api/v1/info, like the sidebar", async () => {
    mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [] });
    await renderApp({
      path: "/settings/integrations",
      info: { integrations: [{ name: "snipeit", configured: false, searchable: false }, { name: "grocy", configured: true, searchable: false }, { name: "spoolman", configured: true, searchable: false }] },
    });
    const snipe = await screen.findByRole("group", { name: "Snipe-IT" });
    // Settings say url + key are saved, but the plugin does not accept them.
    expect(within(snipe).getByText("Not set up")).toBeVisible();
    expect(within(snipe).getByText(/cannot be used/i)).toBeVisible();
    // Grocy has nothing saved in settings, yet the plugin is configured (environment).
    const grocy = screen.getByRole("group", { name: "Grocy" });
    expect(within(grocy).getByText("Configured")).toBeVisible();
    expect(within(grocy).queryByText(/cannot be used/i)).toBeNull();
  });

  it("an undecryptable secret makes the card say so as well", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList({ "integrations.snipeit.api_key": { is_set: true, state: "undecryptable" } }),
      "GET /api/v1/admin/api-keys": [],
    });
    await renderApp({ path: "/settings/integrations", info: { integrations: [{ name: "snipeit", configured: false, searchable: false }] } });
    const snipe = await screen.findByRole("group", { name: "Snipe-IT" });
    expect(within(snipe).getByText("Not set up")).toBeVisible();
    expect(within(snipe).getByText(/cannot be used/i)).toBeVisible();
  });
});
