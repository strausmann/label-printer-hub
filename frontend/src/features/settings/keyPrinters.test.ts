// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { createBody, onlyKnownPrinters, printerNames, restrictionOf } from "./keyPrinters";

const P = [
  { id: "p1", name: "Kitchen QL" },
  { id: "p2", name: "Workshop PT" },
];

describe("restrictionOf", () => {
  it("is all printers for an empty list and only the listed ones otherwise", () => {
    expect(restrictionOf([])).toEqual({ mode: "all", ids: [] });
    expect(restrictionOf(["p2"])).toEqual({ mode: "only", ids: ["p2"] });
  });
});

describe("createBody", () => {
  it("sends no printer list for all printers", () => {
    expect(createBody("k", ["read"], { mode: "all", ids: ["p1"] })).toEqual({ name: "k", scopes: ["read"] });
  });

  it("sends the ticked printers for a key limited to them", () => {
    expect(createBody("k", ["read", "print"], { mode: "only", ids: ["p1"] })).toEqual({ name: "k", scopes: ["read", "print"], allowed_printer_ids: ["p1"] });
  });

  it("never sends a printer list with the admin scope (the hub refuses it)", () => {
    expect(createBody("k", ["admin"], { mode: "only", ids: ["p1"] })).toEqual({ name: "k", scopes: ["admin"] });
  });
});

describe("printerNames", () => {
  it("names the printers in the order of the list, and a removed one as unknown", () => {
    expect(printerNames(["p2", "p1", "gone"], P, "a removed printer")).toBe("Workshop PT, Kitchen QL, a removed printer");
  });

  it("uses the id while the printers are not known yet", () => {
    expect(printerNames(["p1"], undefined, "x")).toBe("p1");
  });
});

describe("onlyKnownPrinters", () => {
  it("drops the ids of printers that were deleted", () => {
    expect(onlyKnownPrinters({ mode: "only", ids: ["gone", "p2"] }, P)).toEqual({ mode: "only", ids: ["p2"] });
  });

  it("leaves an empty list empty when every listed printer is gone, so the warning shows", () => {
    expect(onlyKnownPrinters({ mode: "only", ids: ["gone"] }, P)).toEqual({ mode: "only", ids: [] });
  });

  it("keeps the choice as it is while the printers are not known yet", () => {
    const value = { mode: "only" as const, ids: ["gone"] };
    expect(onlyKnownPrinters(value, undefined)).toBe(value);
  });
});
