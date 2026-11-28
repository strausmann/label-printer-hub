// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderApp, SIGNED_IN } from "../test-utils";

describe("Sidebar", () => {
  it("shows the Labelyard mark next to the display name", async () => {
    await renderApp({ path: "/", info: { display_name: "Workshop" } });
    const aside = screen.getByRole("complementary", { hidden: true });
    const home = within(aside).getByRole("link", { name: "Workshop", hidden: true });
    // One mark per colour scheme; the name next to it carries the meaning, so both are decorative.
    const marks = Array.from(home.querySelectorAll("img"));
    expect(marks.map((img) => img.getAttribute("src"))).toEqual(["/brand/mark.svg", "/brand/mark-dark.svg"]);
    for (const img of marks) expect(img).toHaveAttribute("alt", "");
  });

  it("shows the entries of the shipped modules", async () => {
    await renderApp({ path: "/" });
    const nav = screen.getByRole("navigation", { name: "Main" });
    for (const name of ["Overview", "Printers", "Jobs", "Settings"]) {
      expect(within(nav).getByRole("link", { name })).toBeInTheDocument();
    }
  });

  it("a read session sees no Settings link", async () => {
    await renderApp({ path: "/", session: { ...SIGNED_IN, scope: "read" } });
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Jobs" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Settings" })).toBeNull();
  });

  it("hides entries whose feature is off", async () => {
    await renderApp({ path: "/", info: { integrations: [], features: { sheets: false, calibration: false, asn: false, kept: false } } });
    const nav = screen.getByRole("navigation", { name: "Main" });
    for (const name of ["Sheets", "Sheet archive", "Calibration", "Paperless ASN", "Kept / Hangar / Grocy"]) {
      expect(within(nav).queryByRole("link", { name })).toBeNull();
    }
    // A group whose entries are all hidden shows no heading either.
    expect(within(nav).queryByText("Material")).toBeNull();
    expect(within(nav).queryByText("Integrations")).toBeNull();
  });

  it("shows an entry as soon as its feature is on", async () => {
    await renderApp({ path: "/", info: { features: { sheets: true, asn: true } } });
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Sheets" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Paperless ASN" })).toBeInTheDocument();
    expect(within(nav).getByText("Material")).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Calibration" })).toBeNull();
  });

  it("footer links to about and source", async () => {
    await renderApp({ path: "/", info: { source_url: "https://example.invalid/fork/tree/v1.1.0" } });
    const aside = screen.getByRole("complementary", { hidden: true });
    expect(within(aside).getByRole("link", { name: "About and licences", hidden: true })).toHaveAttribute("href", "/about");
    const source = within(aside).getByRole("link", { name: "Source code", hidden: true });
    expect(source).toHaveAttribute("href", "https://example.invalid/fork/tree/v1.1.0");
    expect(source.getAttribute("rel")).toContain("noopener");
  });

  it("marks the current page", async () => {
    await renderApp({ path: "/jobs" });
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Jobs" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Printers" })).not.toHaveAttribute("aria-current");
  });

  describe("integrations group", () => {
    const set = (snipeit: boolean, grocy: boolean, spoolman: boolean) => [
      { name: "snipeit" as const, configured: snipeit, searchable: false },
      { name: "grocy" as const, configured: grocy, searchable: false },
      { name: "spoolman" as const, configured: spoolman, searchable: false },
    ];

    it("lists a link per configured integration under the heading", async () => {
      await renderApp({ path: "/", info: { integrations: set(true, true, false) } });
      const nav = screen.getByRole("navigation", { name: "Main" });
      const group = within(nav).getByRole("list", { name: "Integrations" });
      expect(within(group).getByRole("link", { name: "Snipe-IT" })).toHaveAttribute("href", "/integrations/snipeit");
      expect(within(group).getByRole("link", { name: "Grocy" })).toHaveAttribute("href", "/integrations/grocy");
    });

    it("an admin does not see an integration that is not set up either", async () => {
      await renderApp({ path: "/", info: { integrations: set(true, true, false) } });
      const nav = screen.getByRole("navigation", { name: "Main" });
      expect(within(nav).queryByText(/Spoolman/)).toBeNull();
      expect(within(nav).queryByText(/Not set up/)).toBeNull();
      expect(within(nav).getByRole("link", { name: "Snipe-IT" })).toBeVisible();
    });

    it("a non-admin does not see it at all", async () => {
      await renderApp({ path: "/", info: { integrations: set(true, true, false) }, session: { ...SIGNED_IN, scope: "print" } });
      const nav = screen.getByRole("navigation", { name: "Main" });
      expect(within(nav).queryByText(/Spoolman/)).toBeNull();
      expect(within(nav).getByRole("link", { name: "Snipe-IT" })).toBeVisible();
    });

    it("with none configured the whole group is gone, for an admin as well", async () => {
      await renderApp({ path: "/", info: { integrations: set(false, false, false) } });
      const nav = screen.getByRole("navigation", { name: "Main" });
      expect(within(nav).queryByText("Integrations")).toBeNull();
      expect(within(nav).queryByRole("list", { name: "Integrations" })).toBeNull();
      expect(within(nav).queryByText(/Not set up/)).toBeNull();
      expect(within(nav).queryByRole("link", { name: /Snipe-IT|Grocy|Spoolman/ })).toBeNull();
    });

    it("marks the open start page", async () => {
      await renderApp({ path: "/integrations/grocy" });
      const nav = screen.getByRole("navigation", { name: "Main" });
      expect(within(nav).getByRole("link", { name: "Grocy" })).toHaveAttribute("aria-current", "page");
    });
  });
});
