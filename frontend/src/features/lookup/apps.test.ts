// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import * as apps from "./apps";
import { contentTypesFor, defaultContentTypeFor, isSpoolLabel, LOOKUP_CONTENT_TYPES, spoolLabelOffered } from "./apps";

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
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }, ["spool_classic"]],
    ["P-touch 18 mm", { backend: "ptouch", tapeMm: 18 }, ["spool_classic", "spool_tower"]],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }, ["spool_classic", "spool_tower"]],
    ["a sheet printer", { backend: "ipp" }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["no printer", undefined, ["spool_classic", "spool_tower", "spool_swatch"]],
  ] as const)("a Spoolman item offers %s: %j", (_, ctx, want) => {
    expect(contentTypesFor("spoolman", ctx)).toEqual(want);
  });

  it.each([4, 6, 9])("a tape no layout fits offers nothing: P-touch %i mm", (tapeMm) => {
    expect(contentTypesFor("spoolman", { backend: "ptouch", tapeMm })).toEqual([]);
  });

  it("a QL width no spool layout fits offers nothing", () => {
    expect(contentTypesFor("spoolman", { backend: "brother_ql", tapeMm: 12 })).toEqual([]);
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
    ["QL, tape not known yet", { hasSwatch: true, backend: "brother_ql" }, "spool_classic"],
    ["no printer", { hasSwatch: true }, "spool_classic"],
    ["no swatch data on a QL", { hasSwatch: false, backend: "brother_ql", tapeMm: 62 }, "qr_two_lines"],
    ["no swatch data on a sheet printer", { hasSwatch: false, backend: "ipp" }, "qr_two_lines"],
  ] as const)("default is classic: Spoolman default on %s", (_, ctx, want) => {
    expect(defaultContentTypeFor("spoolman", ctx)).toBe(want);
  });

  it("spool_swatch is a spool label of its own and is not mapped to classic", () => {
    expect(["spool_swatch", "spool_classic", "spool_tower"].every(isSpoolLabel)).toBe(true);
    expect(isSpoolLabel("qr_two_lines")).toBe(false);
    expect(apps).not.toHaveProperty("canonicalContentType");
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
