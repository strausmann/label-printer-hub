// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import * as apps from "./apps";
import { cartContentTypesFor, contentTypesFor, defaultContentTypeFor, isSpoolLabel, LOOKUP_CONTENT_TYPES, spoolLabelOffered } from "./apps";

describe("content types per app (#346, #493, #503)", () => {
  it("offers exactly Classic, Tower and Swatch for spoolman, and no generic template", () => {
    expect(contentTypesFor("spoolman")).toEqual(["spool_classic", "spool_tower", "spool_swatch"]);
    for (const generic of LOOKUP_CONTENT_TYPES) {
      expect(contentTypesFor("spoolman")).not.toContain(generic);
      expect(contentTypesFor("spoolman", { backend: "brother_ql", tapeMm: 62 })).not.toContain(generic);
    }
  });

  it.each([
    ["QL 29 mm", { backend: "brother_ql", tapeMm: 29 }, ["spool_classic", "spool_swatch"]],
    ["QL 38 mm", { backend: "brother_ql", tapeMm: 38 }, ["spool_classic", "spool_swatch"]],
    ["QL 50 mm", { backend: "brother_ql", tapeMm: 50 }, ["spool_classic", "spool_swatch"]],
    ["QL 54 mm", { backend: "brother_ql", tapeMm: 54 }, ["spool_classic", "spool_swatch"]],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["QL 102 mm", { backend: "brother_ql", tapeMm: 102 }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["P-touch 3.5 mm", { backend: "ptouch", tapeMm: 4 }, ["spool_line"]],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }, ["spool_line"]],
    ["P-touch 9 mm", { backend: "ptouch", tapeMm: 9 }, ["spool_line", "spool_two_lines"]],
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }, ["spool_classic"]],
    ["P-touch 18 mm", { backend: "ptouch", tapeMm: 18 }, ["spool_classic", "spool_tower"]],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }, ["spool_classic", "spool_tower"]],
    ["a sheet printer", { backend: "ipp" }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["no printer", undefined, ["spool_classic", "spool_tower", "spool_swatch"]],
  ] as const)("a Spoolman item offers %s: %j", (_, ctx, want) => {
    expect(contentTypesFor("spoolman", ctx)).toEqual(want);
  });

  it("a medium none of the layouts fits still offers the spool without data layout, never nothing (#503)", () => {
    expect(contentTypesFor("spoolman", { backend: "brother_ql", tapeMm: 12 })).toEqual(["spool_basic"]);
    expect(contentTypesFor("spoolman", { backend: "ptouch", tapeMm: 3 })).toEqual(["spool_basic"]);
  });

  it.each([
    ["no printer", undefined],
    ["a sheet printer", { backend: "ipp" }],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }],
  ] as const)("a spool without spool data offers only Basic: %s", (_, ctx) => {
    expect(contentTypesFor("spoolman", { ...ctx, hasSwatch: false })).toEqual(["spool_basic"]);
    expect(defaultContentTypeFor("spoolman", { ...ctx, hasSwatch: false })).toBe("spool_basic");
  });

  it("the narrow layouts are never offered on a QL or on sheets", () => {
    for (const ctx of [{ backend: "brother_ql", tapeMm: 62 }, { backend: "brother_ql", tapeMm: 29 }, { backend: "ipp" }, undefined]) {
      expect(spoolLabelOffered("spool_line", ctx)).toBe(false);
      expect(spoolLabelOffered("spool_two_lines", ctx)).toBe(false);
    }
  });

  it.each([
    ["P-touch 3.5 mm", { backend: "ptouch", tapeMm: 4 }, "spool_line"],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }, "spool_line"],
    ["P-touch 9 mm", { backend: "ptouch", tapeMm: 9 }, "spool_line"],
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }, "spool_classic"],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }, "spool_classic"],
    ["no printer", undefined, "spool_classic"],
  ] as const)("a spool starts on %s with %s", (_, ctx, want) => {
    expect(defaultContentTypeFor("spoolman", ctx)).toBe(want);
  });

  it("swatch is never offered on P-touch tape", () => {
    for (const tapeMm of [4, 6, 9, 12, 18, 24]) {
      expect(spoolLabelOffered("spool_swatch", { backend: "ptouch", tapeMm })).toBe(false);
    }
  });

  it("while the tape is unknown every layout is offered", () => {
    expect(spoolLabelOffered("spool_swatch", { backend: "brother_ql" })).toBe(true);
    expect(spoolLabelOffered("spool_tower", { backend: "brother_ql" })).toBe(true);
  });

  it("a cart line offers its medium's layouts, the layout without spool data and always its own layout", () => {
    expect(cartContentTypesFor("spoolman", "spool_line", { backend: "ptouch", tapeMm: 9 })).toEqual(["spool_line", "spool_two_lines", "spool_basic"]);
    expect(cartContentTypesFor("spoolman", "spool_classic", { backend: "brother_ql", tapeMm: 62 })).toEqual(["spool_classic", "spool_tower", "spool_swatch", "spool_basic"]);
    expect(cartContentTypesFor("spoolman", "spool_two_lines", undefined)).toEqual(["spool_two_lines", "spool_classic", "spool_tower", "spool_swatch", "spool_basic"]);
    expect(cartContentTypesFor("snipeit", "qr_two_lines")).toEqual(LOOKUP_CONTENT_TYPES);
  });

  it("a Spoolman spool starts on classic without any context, as the quick add from the recent list asks", () => {
    expect(defaultContentTypeFor("spoolman")).toBe("spool_classic");
  });

  it("spool_swatch is a spool label of its own and is not mapped to classic", () => {
    expect(["spool_swatch", "spool_classic", "spool_tower", "spool_line", "spool_two_lines", "spool_basic"].every(isSpoolLabel)).toBe(true);
    expect(isSpoolLabel("qr_two_lines")).toBe(false);
    expect(apps).not.toHaveProperty("canonicalContentType");
  });

  it("other apps do not offer the spool label", () => {
    for (const app of ["snipeit", "grocy"] as const) {
      expect(contentTypesFor(app)).toEqual(LOOKUP_CONTENT_TYPES);
      expect(contentTypesFor(app)).not.toContain("spool_classic");
      expect(defaultContentTypeFor(app)).toBe("qr_two_lines");
    }
  });
});
