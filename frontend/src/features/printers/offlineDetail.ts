// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import type { Translate } from "./printErrorText";

/** An exception class name, as the hub stores it in `last_error` of a failed probe (never the message). */
const CLASS_NAME = /^[A-Z][A-Za-z0-9]*(?:Error|Exception|Timeout)$/;
/** The classes of a failed SNMP reading: the printer, its community or SNMP on the printer. */
const SNMP = new Set(["SnmpQueryError", "SnmpDiscoveryError", "StatusQueryFailedError"]);

/**
 * The words for an offline printer's detail (newcomer walkthrough of 1.8.0-rc.1, which showed "Offline · SnmpQueryError").
 * A probe error's class name becomes a sentence that says what to check; a printer's own wording (`error_state`) stays.
 */
export function offlineDetailText(detail: string | null, t: Translate): string | null {
  if (!detail) return null;
  if (SNMP.has(detail)) {
    return t(msg`No answer over SNMP (UDP 161). Check that the printer is on, that the community in its status discovery is right and that SNMP is on in the printer.`);
  }
  if (CLASS_NAME.test(detail)) return t(msg`The printer did not answer. Check that it is on and that the hub can reach its address.`);
  return detail;
}

/** A printer view's detail in words: an offline printer's probe error is translated, any other detail is shown as sent. */
export function useViewDetail(): (view: { kind: string; detail: string | null }) => string | null {
  const { i18n } = useLingui();
  return (view) => (view.kind === "offline" ? offlineDetailText(view.detail, (d) => i18n._(d)) : view.detail);
}
