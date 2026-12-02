// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg } from "@lingui/core/macro";
import type { Translate } from "../printers/printErrorText";

/**
 * What a failed connection test says, in words (newcomer walkthrough of 1.8.0-rc.1, which showed
 * "connection failed (ConnectError)"). The probe's own codes and the statuses a person can act on get a sentence; any
 * other detail stays as sent. Null when there is nothing to add to the status shown next to it.
 */
export function probeDetailText(result: { status?: number | null; detail?: string | null }, t: Translate): string | null {
  const detail = result.detail?.trim() ?? "";
  // The probe sends a bare "HTTP <status>" for a refused answer; a detail with more to say is kept below.
  const bare = !detail || (result.status != null && detail === `HTTP ${result.status}`);
  if (bare && (result.status === 401 || result.status === 403)) return t(msg`The key was refused. Check the API key.`);
  if (bare && result.status === 404) return t(msg`Nothing answers at this path. Enter the base address, without /api.`);
  if (detail.startsWith("connection failed")) {
    return t(msg`The hub cannot connect to this address. Check the host name and the port, and that the hub's container can reach it.`);
  }
  switch (detail) {
    case "timeout":
      return t(msg`No answer within the timeout. Check the address, and that the hub's container can reach it.`);
    case "invalid URL":
      return t(msg`This is not a valid address.`);
    case "invalid characters in the URL or secret":
      return t(msg`The address or the key contains characters that cannot be sent.`);
  }
  return bare ? null : detail;
}
