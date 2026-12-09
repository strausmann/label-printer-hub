// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, resetPagePrinter, signInWith, test } from "./fixtures";

// #248: a sheet remembers what was printed on each cell. The grid shows it as text; the drawing comes only on a press.
const TYPE_48 = "avery-zweckform-l4736rev";
const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const setLanguage = (page: Page, lang: "de" | "en") => page.evaluate((l) => localStorage.setItem("lph.lang", l), lang);
/** A request that draws a label: the render endpoints, the sheet-page preview and the cell drawing. */
const isRender = (url: string) => /\/api\/v1\/render(\/|$)|\/sheet\/preview$|\/preview\.png$/.test(new URL(url).pathname);

test.describe.serial("what was printed on each cell", () => {
  let page: Page;
  let code = "";
  let cell = 0;

  test.beforeAll(async ({ browser }) => {
    page = await (await browser.newContext({ baseURL: MAIN.url })).newPage();
    await page.goto("/");
    await signInWith(page, mainKey());
    await expect(page.getByRole("navigation", { name: /^(Main|Tabs)$/ }).first()).toBeVisible();
  });
  test.afterAll(async () => {
    await resetPagePrinter(page);
    // Leave the hub as it was found: the sheet of this file is retired.
    if (code) {
      await expect
        .poll(async () => (await page.request.post(`/api/v1/sheets/${code}/discard`, { headers: KEY() })).status(), { timeout: 20_000 })
        .toBe(200);
    }
    await page.context().close();
  });

  test("print onto a sheet → open the cell → rendered label", async () => {
    await setLanguage(page, "en");
    await page.setViewportSize({ width: 1280, height: 900 });
    const items = [{ content_type: "text_two_lines", ref: "CL-1", data: { title: "Cell label check", primary_id: "CL-1" } }];
    const printed = await page.request.post("/api/v1/print/office-page/sheet", { data: { items, placements: [{ new_sheet: { type: TYPE_48 } }] }, headers: KEY() });
    expect(printed.ok(), await printed.text()).toBe(true);
    const [result] = ((await printed.json()) as { pages: { sheet_code: string; cells: number[] }[] }).pages;
    code = result!.sheet_code;
    cell = result!.cells[0]!;
    await expect
      .poll(async () => ((await (await page.request.get(`/api/v1/sheets/${code}`, { headers: KEY() })).json()) as { used: number }).used, { timeout: 30_000 })
      .toBeGreaterThanOrEqual(1);

    await page.goto(`/sheets/${code}`);
    const target = page.getByRole("gridcell", { name: new RegExp(`^Cell ${cell},`) });
    // The grid says what is on the cell in words: the ref and the first line, no drawing.
    await expect(target).toHaveAccessibleName(/CL-1 · Cell label check/);
    await expect(target.getByText("CL-1")).toBeVisible();

    await target.click();
    const panel = page.getByRole("region", { name: `Cell ${cell}` });
    const image = panel.getByRole("img", { name: `The label on cell ${cell}` });
    await expect(image).toBeVisible({ timeout: 20_000 });
    // A real drawing arrived: the browser decoded it.
    expect(await image.evaluate((el) => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);

    await panel.getByRole("button", { name: "Print again" }).click();
    const dialog = page.getByRole("dialog", { name: `Print cell ${cell} again` });
    await expect(dialog.getByRole("heading", { name: "Print onto a sheet" })).toBeVisible();
    await expect(dialog.getByRole("combobox", { name: "Sheet", exact: true })).toHaveValue(code);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  });

  test("no /render or preview.png request on load", async () => {
    await setLanguage(page, "en");
    await page.setViewportSize({ width: 1280, height: 900 });
    const drawn: string[] = [];
    const listen = (request: { url(): string }) => {
      if (isRender(request.url())) drawn.push(request.url());
    };
    page.on("request", listen);
    try {
      await page.goto(`/sheets/${code}`);
      await expect(page.getByRole("gridcell", { name: new RegExp(`^Cell ${cell},.*CL-1`) })).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(drawn).toEqual([]);
      // The listener does see a drawing: opening the cell asks for exactly one.
      await page.getByRole("gridcell", { name: new RegExp(`^Cell ${cell},`) }).click();
      await expect(page.getByRole("img", { name: `The label on cell ${cell}` })).toBeVisible({ timeout: 20_000 });
      expect(drawn.filter((u) => u.endsWith(`/cells/${cell}/preview.png`))).toHaveLength(1);
    } finally {
      page.off("request", listen);
    }
  });

  test("on a phone with the keyboard open the panel's button and the dialog's print button stay reachable", async () => {
    await setLanguage(page, "en");
    // 390 x 500: a phone with the on-screen keyboard up.
    await page.setViewportSize({ width: 390, height: 500 });
    await page.goto(`/sheets/${code}`);
    await page.getByRole("gridcell", { name: new RegExp(`^Cell ${cell},`) }).click();
    const panel = page.getByRole("region", { name: `Cell ${cell}` });
    const again = panel.getByRole("button", { name: "Print again" });
    await again.scrollIntoViewIfNeeded();
    await expect(again).toBeInViewport();
    await again.click();

    const dialog = page.getByRole("dialog", { name: `Print cell ${cell} again` });
    await expect(dialog).toBeVisible();
    // The dialog fits the visible height and scrolls inside itself.
    const box = await dialog.locator("..").boundingBox();
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y + box!.height).toBeLessThanOrEqual(500 + 1);
    const print = dialog.getByRole("button", { name: "Print onto sheet" });
    await print.scrollIntoViewIfNeeded();
    await expect(print).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
    await page.keyboard.press("Escape");
  });
});
