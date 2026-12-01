// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { uniqueEntries } from "./pages";

describe("uniqueEntries", () => {
  it("flattens the pages and keeps the first answer for an id", () => {
    const pages = [
      [
        { id: "a", n: 1 },
        { id: "b", n: 1 },
      ],
      [
        { id: "b", n: 2 },
        { id: "c", n: 2 },
      ],
    ];
    expect(uniqueEntries(pages)).toEqual([
      { id: "a", n: 1 },
      { id: "b", n: 1 },
      { id: "c", n: 2 },
    ]);
  });

  it("gives an empty list without pages", () => {
    expect(uniqueEntries(undefined)).toEqual([]);
  });
});
