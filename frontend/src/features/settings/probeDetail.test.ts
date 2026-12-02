// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { MessageDescriptor } from "@lingui/core";
import { describe, expect, it } from "vitest";
import { probeDetailText } from "./probeDetail";

const t = (d: MessageDescriptor) => d.message ?? String(d.id);

describe("probeDetailText (newcomer walkthrough: \"connection failed (ConnectError)\")", () => {
  it.each([
    [{ status: null, detail: "connection failed (ConnectError)" }, "The hub cannot connect to this address. Check the host name and the port, and that the hub's container can reach it."],
    [{ status: null, detail: "timeout" }, "No answer within the timeout. Check the address, and that the hub's container can reach it."],
    [{ status: null, detail: "invalid URL" }, "This is not a valid address."],
    [{ status: null, detail: "invalid characters in the URL or secret" }, "The address or the key contains characters that cannot be sent."],
    [{ status: 401, detail: "HTTP 401" }, "The key was refused. Check the API key."],
    [{ status: 403, detail: "HTTP 403" }, "The key was refused. Check the API key."],
    [{ status: 404, detail: "HTTP 404" }, "Nothing answers at this path. Enter the base address, without /api."],
  ])("%j reads in words", (result, words) => {
    expect(probeDetailText(result, t)).toBe(words);
  });

  it("never shows an exception class name", () => {
    expect(probeDetailText({ status: null, detail: "connection failed (ReadError)" }, t)).not.toContain("ReadError");
  });

  it("keeps any other detail as sent, and has nothing to add for a bare status", () => {
    expect(probeDetailText({ status: null, detail: "Grocy 4.2 answered" }, t)).toBe("Grocy 4.2 answered");
    expect(probeDetailText({ status: 500, detail: "HTTP 500" }, t)).toBeNull();
  });
});
