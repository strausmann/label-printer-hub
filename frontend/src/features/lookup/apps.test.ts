// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { canonicalContentType, contentTypesFor, defaultContentTypeFor, isSpoolLabel, LOOKUP_CONTENT_TYPES } from "./apps";

describe("content types per app (#346, #493)", () => {
  it("offers classic and tower first for spoolman only", () => {
    expect(contentTypesFor("spoolman").slice(0, 2)).toEqual(["spool_classic", "spool_tower"]);
    expect(contentTypesFor("spoolman").slice(2)).toEqual(LOOKUP_CONTENT_TYPES);
  });

  it("never offers spool_swatch", () => {
    for (const ctx of [undefined, { backend: "ipp" }, { backend: "brother_ql", tapeMm: 62 }, { backend: "ptouch", tapeMm: 24 }]) {
      expect(contentTypesFor("spoolman", ctx)).not.toContain("spool_swatch");
    }
  });

  it.each([
    ["QL 29 mm", { backend: "brother_ql", tapeMm: 29 }],
    ["QL 38 mm", { backend: "brother_ql", tapeMm: 38 }],
    ["QL 50 mm", { backend: "brother_ql", tapeMm: 50 }],
    ["QL 54 mm", { backend: "brother_ql", tapeMm: 54 }],
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }],
  ] as const)("tower is hidden on %s", (_, ctx) => {
    expect(contentTypesFor("spoolman", ctx)).not.toContain("spool_tower");
    expect(contentTypesFor("spoolman", ctx)).toContain("spool_classic");
  });

  it.each([
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }],
    ["QL 102 mm", { backend: "brother_ql", tapeMm: 102 }],
    ["P-touch 18 mm", { backend: "ptouch", tapeMm: 18 }],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }],
    ["a sheet printer", { backend: "ipp" }],
  ] as const)("both layouts are offered on %s", (_, ctx) => {
    expect(contentTypesFor("spoolman", ctx).slice(0, 2)).toEqual(["spool_classic", "spool_tower"]);
  });

  it.each([4, 6, 9])("classic hidden below 12 mm on ptouch (%i mm)", (tapeMm) => {
    const offered = contentTypesFor("spoolman", { backend: "ptouch", tapeMm });
    expect(offered).not.toContain("spool_classic");
    expect(offered).not.toContain("spool_tower");
  });

  // The start layout of a Spoolman item: Classic with swatch data wherever Classic is offered.
  it.each([
    ["sheet printer", { hasSwatch: true, backend: "ipp" }, "spool_classic"],
    ["QL 62 mm", { hasSwatch: true, backend: "brother_ql", tapeMm: 62 }, "spool_classic"],
    ["QL 102 mm", { hasSwatch: true, backend: "brother_ql", tapeMm: 102 }, "spool_classic"],
    ["QL 54 mm", { hasSwatch: true, backend: "brother_ql", tapeMm: 54 }, "spool_classic"],
    ["QL 29 mm", { hasSwatch: true, backend: "brother_ql", tapeMm: 29 }, "spool_classic"],
    ["P-touch 24 mm", { hasSwatch: true, backend: "ptouch", tapeMm: 24 }, "spool_classic"],
    ["P-touch 12 mm", { hasSwatch: true, backend: "ptouch", tapeMm: 12 }, "spool_classic"],
    ["P-touch 9 mm (no spool label for that tape)", { hasSwatch: true, backend: "ptouch", tapeMm: 9 }, "qr_two_lines"],
    ["QL 12 mm (no spool label for that tape)", { hasSwatch: true, backend: "brother_ql", tapeMm: 12 }, "qr_two_lines"],
    ["QL, tape not known yet", { hasSwatch: true, backend: "brother_ql" }, "qr_two_lines"],
    ["no printer", { hasSwatch: true }, "qr_two_lines"],
    ["no swatch data on a QL", { hasSwatch: false, backend: "brother_ql", tapeMm: 62 }, "qr_two_lines"],
    ["no swatch data on a sheet printer", { hasSwatch: false, backend: "ipp" }, "qr_two_lines"],
  ] as const)("default is classic: Spoolman default on %s", (_, ctx, want) => {
    expect(defaultContentTypeFor("spoolman", ctx)).toBe(want);
  });

  it("the old value means classic", () => {
    expect(canonicalContentType("spool_swatch")).toBe("spool_classic");
    expect(canonicalContentType("spool_tower")).toBe("spool_tower");
    expect(canonicalContentType("qr_two_lines")).toBe("qr_two_lines");
    expect(["spool_swatch", "spool_classic", "spool_tower"].every(isSpoolLabel)).toBe(true);
    expect(isSpoolLabel("qr_two_lines")).toBe(false);
  });

  it("without any context a Spoolman item starts on the default", () => {
    expect(defaultContentTypeFor("spoolman")).toBe("qr_two_lines");
  });

  it("other apps do not offer the spool label", () => {
    for (const app of ["snipeit", "grocy"] as const) {
      expect(contentTypesFor(app)).toEqual(LOOKUP_CONTENT_TYPES);
      expect(contentTypesFor(app)).not.toContain("spool_classic");
      expect(defaultContentTypeFor(app)).toBe("qr_two_lines");
      expect(defaultContentTypeFor(app, { hasSwatch: true, backend: "ipp" })).toBe("qr_two_lines");
    }
  });
});
