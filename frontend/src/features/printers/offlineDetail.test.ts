// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { MessageDescriptor } from "@lingui/core";
import { describe, expect, it } from "vitest";
import { offlineDetailText } from "./offlineDetail";

const t = (d: MessageDescriptor) => d.message ?? String(d.id);

describe("offlineDetailText", () => {
  it("puts an SNMP failure into words with what to check", () => {
    const text = offlineDetailText("SnmpQueryError", t);
    expect(text).toBe("No answer over SNMP (UDP 161). Check that the printer is on, that the community in its status discovery is right and that SNMP is on in the printer.");
  });

  it.each(["SnmpDiscoveryError", "StatusQueryFailedError"])("treats %s as an SNMP failure", (name) => {
    expect(offlineDetailText(name, t)).toMatch(/^No answer over SNMP/);
  });

  it.each(["TimeoutError", "IppUnreachableError", "ConnectionRefusedError", "OSError", "PrinterOfflineError"])(
    "never shows the class name %s",
    (name) => {
      const text = offlineDetailText(name, t);
      expect(text).toBe("The printer did not answer. Check that it is on and that the hub can reach its address.");
      expect(text).not.toContain(name);
    },
  );

  it("keeps a printer's own wording (error_state) as it is", () => {
    expect(offlineDetailText("Paper jam", t)).toBe("Paper jam");
  });

  it("has nothing to say without a detail", () => {
    expect(offlineDetailText(null, t)).toBeNull();
  });
});
