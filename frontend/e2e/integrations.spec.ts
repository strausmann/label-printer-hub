// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

const SHOTS = process.env.E2E_SHOTS_DIR;
const shot = async (page: Page, name: string, fullPage = false) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, name), fullPage });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

test.describe("integrations", () => {
  test("sidebar Snipe-IT, enter 42, the item view opens", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Snipe-IT" }).click();
    await expect(page).toHaveURL(/\/integrations\/snipeit$/);
    await expect(page.getByRole("heading", { level: 1, name: "Snipe-IT" })).toBeVisible();
    await expect(page.getByRole("main").getByText("Configured", { exact: true })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Find an asset or location" })).toBeFocused();
    await shot(page, "eint-snipeit-desktop-empty.png");

    await page.getByRole("textbox", { name: "Find an asset or location" }).fill("42");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/42$/);
    await expect(page.getByRole("heading", { level: 1, name: "Snipe-IT item" })).toBeVisible();

    // The item is now in the recent list of the start page, and survives a reload.
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Snipe-IT" }).click();
    const recent = page.getByRole("list", { name: "Recently opened" });
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await page.reload();
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await expect(recent.getByText("42")).toBeVisible();
    await shot(page, "eint-snipeit-desktop.png");

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await shot(page, "eint-snipeit-phone.png");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("the global search offers a lookup per integration and Enter opens the first", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("combobox", { name: "Search" }).fill("HH-AK0042");
    const options = page.getByRole("option");
    await expect(options).toHaveCount(3);
    await expect(options.first()).toHaveText("Look up HH-AK0042 in Snipe-IT");
    await shot(page, "eint-search-desktop.png");

    // On a phone the search is a magnifier that opens a dialog (#320).
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("header").getByRole("button", { name: "Search", exact: true }).click();
    await page.getByRole("dialog", { name: "Search" }).getByRole("combobox", { name: "Search" }).fill("HH-AK0042");
    await expect(options).toHaveCount(3);
    await shot(page, "eint-search-phone.png");
    expect(await noSideScroll(page)).toBe(true);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/HH-AK0042$/);
  });

  test("phone: the Overview has an Integrations tile per app and the start page fits", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    const tiles = page.getByRole("region", { name: "Integrations" });
    await expect(tiles).toBeVisible();
    await expect(tiles.getByRole("link")).toHaveCount(3);
    await tiles.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await shot(page, "eint-overview-phone.png");
    expect(await noSideScroll(page)).toBe(true);

    await tiles.getByRole("link", { name: /Grocy/ }).click();
    await expect(page).toHaveURL(/\/integrations\/grocy$/);
    await expect(page.getByRole("textbox", { name: "Find a product" })).toBeVisible();
    await shot(page, "eint-grocy-phone.png");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("a pasted label link is routed to its item", async ({ signedInPage: page }) => {
    await page.goto("/integrations/grocy");
    const field = page.getByRole("textbox", { name: "Find a product" });
    await field.fill("https://hub.example.invalid/spool/7");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/spoolman\/7$/);
    await expect(page.getByRole("heading", { level: 1, name: "Spoolman item" })).toBeVisible();
  });
});


test.describe("Spoolman spool list (#383)", () => {
  // A spool offers Classic, Tower and Swatch only (#503). The P-touch fixture (12 mm) carries Classic alone, so the test
  // runs on the QL fixture, whose status is served with 62 mm loaded (the hub does not poll the mock), as lookup.spec.ts does.
  test.use({ serviceWorkers: "block" });
  test("filters, ticks the spools shown and puts them into the cart with the chosen layout", async ({ signedInPage: page }) => {
    const printers = (await (await page.request.get("/api/v1/printers")).json()) as { id: string; name: string }[];
    const ql = printers.find((p) => p.name === "Office QL-820NWB")!;
    await page.route(new RegExp(`/api/v1/printers/${ql.id}/status$`), async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as Record<string, unknown>;
      Object.assign(body, { online: true, polled: true, stale: false, tape_loaded: "62mm", tape_width_mm: 62, last_probe_age_s: 3, note: null });
      await route.fulfill({ response, json: body });
    });
    await page.evaluate((id) => localStorage.setItem("lph.printer", id), ql.id);
    await page.goto("/integrations/spoolman");
    const list = page.getByRole("list", { name: "All spools" });
    await expect(list.getByRole("listitem")).toHaveCount(7);
    await page.getByRole("searchbox", { name: "Filter the spools" }).fill("tecbears");
    await expect(list.getByRole("listitem")).toHaveCount(3);
    await page.getByRole("checkbox", { name: "Select all shown (3)" }).check();
    // The list has its own printer picker, and what it picks is the printer the cart opens on (#491).
    const printer = page.getByRole("combobox", { name: "Printer", exact: true });
    await expect(printer).toBeVisible();
    const picked = await printer.inputValue();
    await page.getByRole("combobox", { name: "Layout", exact: true }).selectOption("spool_swatch");
    const preview = page.getByRole("complementary", { name: "Preview" });
    await expect(preview.getByText("Spool label, swatch, for example TecBears PETG Orange.")).toBeVisible();
    await page.getByRole("button", { name: "Add 3 to the cart" }).click();
    await page.getByRole("link", { name: "Open the cart" }).click();
    const cart = page.getByRole("list", { name: "Cart" });
    await expect(cart.getByRole("listitem")).toHaveCount(3);
    // In ID order, each with the layout chosen in the list, and each still changeable.
    await expect(cart.getByRole("link")).toHaveText(["TecBears PETG Orange", "TecBears PLA Matte Black", "TecBears PLA Dual Silk Red/Blue"]);
    await expect(cart.getByRole("combobox", { name: "Layout of TecBears PETG Orange" })).toHaveValue("spool_swatch");
    await expect(page.getByRole("combobox", { name: "Printer", exact: true })).toHaveValue(picked);
    await page.getByRole("button", { name: "Empty the cart" }).click();
    await page.evaluate(() => localStorage.removeItem("lph.printer"));
  });
});

test.describe("Spoolman label fields", () => {
  test("the Spoolman label fields keep a changed key", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations");
    const card = page.getByRole("group", { name: "Spoolman" });
    await card.getByRole("button", { name: "Label fields" }).click();
    const field = card.getByRole("textbox", { name: "Pressure advance field" });
    await expect(field).toHaveValue("flowdynamics");
    await field.fill("pa_k");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByText("Saved")).toBeVisible();
    await shot(page, "t15h-spoolman-fields-1280.png", true);

    await page.reload();
    await card.getByRole("button", { name: "Label fields" }).click();
    await expect(card.getByRole("textbox", { name: "Pressure advance field" })).toHaveValue("pa_k");

    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "t15h-spoolman-fields-390.png", true);
    expect(await noSideScroll(page)).toBe(true);

    // Back to the default, so other specs see the shipped key.
    await card.getByRole("textbox", { name: "Pressure advance field" }).fill("flowdynamics");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByText("Saved")).toBeVisible();
  });
});
