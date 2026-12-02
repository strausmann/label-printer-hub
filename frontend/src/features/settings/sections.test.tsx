// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { initI18n } from "../../i18n";
import { SECTION_WIDTH } from "../ui";
import { Section } from "./sections";

initI18n("en");

// One width per section: the container sets it, the blocks inside fill it (design rule of 1.8.0).
describe("Section", () => {
  it("sets the content width once, on the section container", () => {
    render(<Section title="Printers" intro="A long introduction"><p>block</p></Section>);
    const section = screen.getByRole("region", { name: "Printers" });
    for (const cls of SECTION_WIDTH.split(" ")) expect(section).toHaveClass(cls);
  });

  it("does not cap the intro text on its own", () => {
    render(<Section title="Printers" intro="A long introduction"><p>block</p></Section>);
    expect(screen.getByText("A long introduction").className).not.toMatch(/max-w-/);
  });
});
