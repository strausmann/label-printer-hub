// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema.gen";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { reloadCart } from "../lookup/cart";
import { apiErrorBody, mockApi, pngResponse, respond, sheetRead, type Call } from "../test-api";
import { P, routes, sheet as summary } from "./print/testkit";

type Schemas = components["schemas"];
type CellRead = Schemas["CellRead"];
type CellLabelRead = Schemas["CellLabelRead"];

const CODE = "L4736-0001";
const SHEET = `/api/v1/sheets/${CODE}`;
const PRINT_SESSION = { ...SIGNED_IN, scope: "print" as const };
const READ_SESSION = { ...SIGNED_IN, scope: "read" as const };
const PREVIEW = `/api/v1/print/${P}/sheet/preview`;

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });

const base = (n: number, over: Partial<CellRead> = {}): CellRead => ({
  cell: n,
  state: "used",
  source: "hub",
  ref: null,
  purpose: null,
  marked_by_hand: false,
  is_id_cell: false,
  job_id: null,
  updated_at: "2026-11-19T10:42:00Z",
  printed_at: null,
  summary: null,
  ...over,
});

/** Cell 1 a Snipe-IT asset, 2 a raw listing label, 3 a spool label, 4 printed before 1.8.0, 5 by hand, 6 the sheet code. */
function cells(): CellRead[] {
  return [
    base(1, {
      source: "snipeit",
      ref: "ASSET-0101",
      purpose: "Laptop dock",
      job_id: "aaaaaaaa-0000-4000-8000-000000004312",
      printed_at: "2026-11-19T10:42:00Z",
      summary: { first_line: "Laptop dock", content_type: "qr_two_lines" },
    }),
    base(2, { source: "api", ref: "K-1", purpose: "Kallax shelf", printed_at: "2026-11-19T10:42:00Z", summary: { first_line: "Kallax shelf", content_type: "qr_with_listing" } }),
    base(3, { source: "api", ref: null, purpose: "PLA black", printed_at: "2026-11-19T10:42:00Z", summary: { first_line: "PLA black", content_type: "spool_swatch" } }),
    base(4, { source: "grocy", ref: "7", purpose: "Flour" }),
    base(5, { source: "manual", marked_by_hand: true, purpose: "Spare", updated_at: "2026-11-02T08:00:00Z" }),
    base(6, { source: "hub", is_id_cell: true }),
  ];
}

const LISTING_ITEMS = [
  { item: "A — Screws", qr_payload: null },
  { item: "B — Nuts", qr_payload: null },
];
const SWATCH = { spool_id: 9, language: "en", title: "PLA black", color_hexes: ["000000"] };

const label = (n: number, over: Partial<CellLabelRead> = {}): CellLabelRead => ({
  cell: n,
  state: "used",
  is_id_cell: false,
  marked_by_hand: false,
  printed_at: "2026-11-19T10:42:00Z",
  recorded: true,
  url: null,
  label: null,
  ...over,
});

const LABELS: Record<number, CellLabelRead> = {
  1: label(1, {
    url: "https://assets.example.invalid/hardware/101",
    label: {
      source: "snipeit",
      ref: "ASSET-0101",
      purpose: "Laptop dock",
      content_type: "qr_two_lines",
      label_data: { source_app: "snipeit", title: "Laptop dock", primary_id: "ASSET-0101", qr_payload: "https://assets.example.invalid/hardware/101", secondary: [] },
      layout: { requested_content_type: "qr_two_lines", mapped: false },
    },
  }),
  2: label(2, {
    label: {
      source: "api",
      ref: "K-1",
      purpose: "Kallax shelf",
      content_type: "qr_with_listing",
      label_data: { source_app: "manual", title: "Kallax shelf", primary_id: "K-1", qr_payload: "K-1", secondary: ["Left"], items: LISTING_ITEMS, swatch: null },
      layout: { requested_content_type: "qr_with_listing", mapped: false },
    },
  }),
  3: label(3, {
    label: {
      source: "api",
      ref: null,
      purpose: "PLA black",
      content_type: "spool_swatch",
      label_data: { source_app: "manual", title: null, primary_id: null, qr_payload: "spool-9", secondary: [], items: [], swatch: SWATCH },
      layout: { requested_content_type: "spool_swatch", mapped: false },
    },
  }),
};

function sheetWithCells() {
  const s = sheetRead(CODE, { used: [] });
  const list = cells();
  return { ...s, cells: list, used: list.length, free: s.total - list.length };
}

function api(extra: Record<string, unknown> = {}) {
  const r = routes({ sheets: [summary(CODE, 6)] });
  const fixtures: Record<string, unknown> = {};
  for (const [n, body] of Object.entries(LABELS)) {
    fixtures[`GET ${SHEET}/cells/${n}`] = body;
    fixtures[`GET ${SHEET}/cells/${n}/preview.png`] = () => pngResponse();
  }
  return mockApi({ ...r, [`GET ${SHEET}`]: sheetWithCells(), ...fixtures, ...extra });
}

async function open(session: typeof PRINT_SESSION | typeof READ_SESSION = PRINT_SESSION, extra: Record<string, unknown> = {}) {
  const mocked = api(extra);
  await renderApp({ path: `/sheets/${CODE}`, session });
  await screen.findByRole("heading", { level: 1, name: CODE });
  return mocked;
}

const gridCell = (n: number) => screen.getByRole("gridcell", { name: new RegExp(`^Cell ${n},`) });
const panel = () => screen.getByRole("region", { name: /^Cell \d+$/ });
const renders = (calls: Call[]) => calls.filter((c) => c.path.endsWith("/preview.png") || c.path.startsWith("/api/v1/render"));
const cellReads = (calls: Call[]) => calls.filter((c) => /\/cells\/\d+$/.test(c.path));

/** A container as wide as a desktop: the grid then has room for the text in its cells. */
function wideGrid() {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 760 });
  return () => {
    if (original) Object.defineProperty(HTMLElement.prototype, "clientWidth", original);
  };
}

beforeEach(() => {
  localStorage.clear();
  reloadCart();
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("the cells of a sheet (#248)", () => {
  it("used cell shows icon, ref and first line", async () => {
    const restore = wideGrid();
    try {
      const { calls } = await open();
      const one = gridCell(1);
      expect(within(one).getByText("ASSET-0101")).toBeInTheDocument();
      expect(within(one).getByText("Laptop dock")).toBeInTheDocument();
      expect(one.querySelector('[data-cell-icon="snipeit"]')).not.toBeNull();
      // The text is in the grid; nothing was rendered or read to show it.
      expect(renders(calls)).toHaveLength(0);
      expect(cellReads(calls)).toHaveLength(0);
    } finally {
      restore();
    }
  });

  it("a narrow grid keeps the icon and leaves the text to the cell's name", async () => {
    await open();
    const one = gridCell(1);
    expect(one.querySelector('[data-cell-icon="snipeit"]')).not.toBeNull();
    expect(within(one).queryByText("Laptop dock")).toBeNull();
    expect(one).toHaveAccessibleName(/ASSET-0101 · Laptop dock/);
  });

  it("click opens the rendered label", async () => {
    const { calls } = await open();
    expect(renders(calls)).toHaveLength(0);
    await userEvent.click(gridCell(1));
    const region = await screen.findByRole("region", { name: "Cell 1" });
    const image = await within(region).findByRole("img", { name: "The label on cell 1" });
    expect(image.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    expect(calls.filter((c) => c.path === `${SHEET}/cells/1/preview.png`)).toHaveLength(1);
    expect(within(region).getByText("Snipe-IT · ASSET-0101")).toBeVisible();
    expect(within(region).getByRole("link", { name: /job/ })).toHaveAttribute("href", "/jobs/aaaaaaaa-0000-4000-8000-000000004312");
  });

  it("says in words when the label cannot be drawn, or took too long", async () => {
    await open(PRINT_SESSION, {
      [`GET ${SHEET}/cells/1/preview.png`]: () => respond(422, apiErrorBody("cell_preview_unavailable", "The stored label cannot be drawn.")),
      [`GET ${SHEET}/cells/2/preview.png`]: () => respond(504, apiErrorBody("render_timeout", "Rendering took too long.")),
    });
    await userEvent.click(gridCell(1));
    expect(await within(panel()).findByText(/This label cannot be drawn any more/)).toBeVisible();
    await userEvent.click(gridCell(2));
    expect(await within(panel()).findByText(/Drawing the label took too long/)).toBeVisible();
    expect(within(panel()).getByRole("button", { name: "Draw it again" })).toBeVisible();
  });

  it("print again opens the dialog with the item", async () => {
    const { calls } = await open();
    await userEvent.click(gridCell(1));
    const again = await within(await screen.findByRole("region", { name: "Cell 1" })).findByRole("button", { name: "Print again" });
    await userEvent.click(again);
    const dialog = await screen.findByRole("dialog", { name: "Print cell 1 again" });
    expect(within(dialog).getByRole("heading", { name: "Print onto a sheet" })).toBeVisible();
    await waitFor(() => expect(calls.filter((c) => c.path === PREVIEW).length).toBeGreaterThan(0));
    const request = JSON.parse(calls.filter((c) => c.path === PREVIEW).at(-1)!.body!) as Schemas["SheetPrintRequest"];
    expect(request.items).toEqual([{ content_type: "qr_two_lines", lookup: { app: "snipeit", identifier: "ASSET-0101" } }]);
    expect(request.placements[0]).toMatchObject({ sheet: CODE });
  });

  it("print again of a listing label keeps its items", async () => {
    const { calls } = await open();
    await userEvent.click(gridCell(2));
    await userEvent.click(await within(await screen.findByRole("region", { name: "Cell 2" })).findByRole("button", { name: "Print again" }));
    await screen.findByRole("dialog", { name: "Print cell 2 again" });
    await waitFor(() => expect(calls.filter((c) => c.path === PREVIEW).length).toBeGreaterThan(0));
    const request = JSON.parse(calls.filter((c) => c.path === PREVIEW).at(-1)!.body!) as Schemas["SheetPrintRequest"];
    expect(request.items).toEqual([
      {
        content_type: "qr_with_listing",
        source: "api",
        ref: "K-1",
        purpose: "Kallax shelf",
        data: { title: "Kallax shelf", primary_id: "K-1", qr_payload: "K-1", secondary: ["Left"], items: LISTING_ITEMS },
      },
    ]);
  });

  it("print again of a label Grocy sent itself prints its stored data, not a lookup of its Grocycode", async () => {
    const grocy = label(4, {
      label: {
        source: "grocy",
        ref: "grcy:p:12",
        purpose: "Flour",
        content_type: "qr_two_lines",
        label_data: { source_app: "grocy", title: "Flour", primary_id: "grcy:p:12", qr_payload: "grcy:p:12", secondary: [] },
        layout: { requested_content_type: "qr_two_lines", mapped: false },
      },
    });
    const sheet = sheetWithCells();
    sheet.cells[3] = base(4, { source: "grocy", ref: "grcy:p:12", purpose: "Flour", printed_at: "2026-11-19T10:42:00Z", summary: { first_line: "grcy:p:12", content_type: "qr_two_lines" } });
    const { calls } = await open(PRINT_SESSION, {
      [`GET ${SHEET}`]: sheet,
      [`GET ${SHEET}/cells/4`]: grocy,
      [`GET ${SHEET}/cells/4/preview.png`]: () => pngResponse(),
    });
    await userEvent.click(gridCell(4));
    await userEvent.click(await within(await screen.findByRole("region", { name: "Cell 4" })).findByRole("button", { name: "Print again" }));
    await screen.findByRole("dialog", { name: "Print cell 4 again" });
    await waitFor(() => expect(calls.filter((c) => c.path === PREVIEW).length).toBeGreaterThan(0));
    const request = JSON.parse(calls.filter((c) => c.path === PREVIEW).at(-1)!.body!) as Schemas["SheetPrintRequest"];
    expect(request.items).toEqual([
      { content_type: "qr_two_lines", source: "grocy", ref: "grcy:p:12", purpose: "Flour", data: { title: "Flour", primary_id: "grcy:p:12", qr_payload: "grcy:p:12" } },
    ]);
  });

  it("a raw label whose code is withheld from the key is not offered to print again", async () => {
    const withheld = label(2, { label: { ...LABELS[2]!.label!, label_data: { ...LABELS[2]!.label!.label_data, qr_payload: null } } });
    await open(PRINT_SESSION, { [`GET ${SHEET}/cells/2`]: withheld });
    await userEvent.click(gridCell(2));
    const region = await screen.findByRole("region", { name: "Cell 2" });
    const again = await within(region).findByRole("button", { name: "Print again" });
    await waitFor(() => expect(again).toBeDisabled());
    expect(again).toHaveAccessibleDescription(/only an admin key can print it again/);
  });

  it("a label the sheet type drew without a code is offered to print again", async () => {
    const mapped = label(2, {
      label: {
        ...LABELS[2]!.label!,
        content_type: "text_two_lines",
        label_data: { ...LABELS[2]!.label!.label_data, qr_payload: null, items: [] },
        layout: { requested_content_type: "qr_two_lines", mapped: true },
      },
    });
    await open(PRINT_SESSION, { [`GET ${SHEET}/cells/2`]: mapped });
    await userEvent.click(gridCell(2));
    const region = await screen.findByRole("region", { name: "Cell 2" });
    const again = await within(region).findByRole("button", { name: "Print again" });
    await waitFor(() => expect(again).toBeEnabled());
    expect(within(region).queryByText(/only an admin key can print it again/)).toBeNull();
  });

  it("print again of a spool label keeps its swatch", async () => {
    const { calls } = await open();
    await userEvent.click(gridCell(3));
    await userEvent.click(await within(await screen.findByRole("region", { name: "Cell 3" })).findByRole("button", { name: "Print again" }));
    await screen.findByRole("dialog", { name: "Print cell 3 again" });
    await waitFor(() => expect(calls.filter((c) => c.path === PREVIEW).length).toBeGreaterThan(0));
    const request = JSON.parse(calls.filter((c) => c.path === PREVIEW).at(-1)!.body!) as Schemas["SheetPrintRequest"];
    expect(request.items[0]).toMatchObject({ content_type: "spool_swatch", data: { qr_payload: "spool-9", swatch: SWATCH } });
  });

  it("a read key sees the label but is not offered to print it", async () => {
    await open(READ_SESSION);
    await userEvent.click(gridCell(1));
    const region = await screen.findByRole("region", { name: "Cell 1" });
    await within(region).findByRole("img", { name: "The label on cell 1" });
    expect(within(region).queryByRole("button", { name: "Print again" })).toBeNull();
  });

  it("open in integration only with url", async () => {
    await open();
    await userEvent.click(gridCell(1));
    const link = await within(await screen.findByRole("region", { name: "Cell 1" })).findByRole("link", { name: "Open in Snipe-IT" });
    expect(link).toHaveAttribute("href", "https://assets.example.invalid/hardware/101");
    expect(link).toHaveAttribute("target", "_blank");
    await userEvent.click(gridCell(2));
    const two = await screen.findByRole("region", { name: "Cell 2" });
    await within(two).findByRole("button", { name: "Print again" });
    expect(within(two).queryByRole("link", { name: /^Open in/ })).toBeNull();
  });

  it("not recorded / marked by hand / sheet code", async () => {
    const restore = wideGrid();
    try {
      const { calls } = await open();
      expect(within(gridCell(4)).getByText("Not recorded")).toBeInTheDocument();
      expect(within(gridCell(5)).getByText("Marked by hand")).toBeInTheDocument();
      expect(within(gridCell(6)).getByText("Sheet code")).toBeInTheDocument();

      await userEvent.click(gridCell(4));
      let region = await screen.findByRole("region", { name: "Cell 4" });
      expect(within(region).getByText(/did not keep what was printed on it/)).toBeVisible();
      expect(within(region).getByRole("button", { name: "Print again" })).toBeDisabled();

      await userEvent.click(gridCell(5));
      region = await screen.findByRole("region", { name: "Cell 5" });
      expect(within(region).getByText(/marked this cell as used by hand/)).toBeVisible();
      expect(within(region).getByText("Spare")).toBeVisible();

      await userEvent.click(gridCell(6));
      region = await screen.findByRole("region", { name: "Cell 6" });
      expect(within(region).getByText(/holds the code of the sheet itself/)).toBeVisible();

      // None of the three has a stored label: nothing was read or drawn for them.
      expect(renders(calls)).toHaveLength(0);
      expect(cellReads(calls)).toHaveLength(0);
    } finally {
      restore();
    }
  });

  it("closes, and a free cell opens no panel", async () => {
    await open();
    await userEvent.click(gridCell(1));
    const region = await screen.findByRole("region", { name: "Cell 1" });
    await userEvent.click(within(region).getByRole("button", { name: "Close the cell" }));
    expect(screen.queryByRole("region", { name: /^Cell \d+$/ })).toBeNull();
    await userEvent.click(gridCell(30));
    expect(screen.queryByRole("region", { name: /^Cell \d+$/ })).toBeNull();
  });
});
