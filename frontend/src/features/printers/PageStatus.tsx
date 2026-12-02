// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { useSession } from "../../app/session";
import type { Printer, PrinterStatus } from "./api";
import { MarkerSwatch } from "./MarkerSwatch";
import { unknownKind } from "./model";
import { useReasonWord } from "./reasons";

/**
 * A page printer that never answered (#206): the hub stamps `captured_at` even then, so the
 * stamp proves nothing. Nothing is known when it is not online and reports neither a supply nor a tray.
 */
export const noAnswerYet = (status: PrinterStatus | undefined): boolean =>
  !status || (status.online == null && !status.markers?.length && !status.trays?.length);

/**
 * The markers of a status that is a reading of the printer now. A stale or unpolled status is no reading, and its row
 * says "Supplies not known", so the material headlines must not count what it caches (#274).
 */
const knownMarkers = (status: PrinterStatus | undefined): NonNullable<PrinterStatus["markers"]> =>
  unknownKind(status) ? [] : (status?.markers ?? []);

/**
 * A supply is reported empty. Level sentinels (-1 unknown, -3 some remaining) arrive as neither `low` nor `empty`, so
 * they count as nothing here. An empty level is information, never a block (#274).
 */
export const supplyEmpty = (status: PrinterStatus | undefined): boolean => knownMarkers(status).some((m) => m.empty);

/** A supply is running low and none that is merely low is empty: the page printer's counterpart of "tape running out". */
export const supplyLowOnly = (status: PrinterStatus | undefined): boolean => knownMarkers(status).some((m) => m.low && !m.empty);

/** "Ready · black reported empty": the supplies a ready page printer reports as empty, in words and with a shape. */
export function ReportedEmptyLine({ names }: { names: string[] }) {
  const { t } = useLingui();
  if (names.length === 0) return null;
  const list = names.join(", ");
  return (
    <span className="flex min-w-0 items-start gap-2 text-small font-bold text-bad">
      <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true" focusable="false" className="mt-1.5 shrink-0 fill-current">
        <rect x="0.5" y="0.5" width="9" height="9" />
      </svg>
      <span className="min-w-0 [overflow-wrap:anywhere]">{t`${list} reported empty`}</span>
    </span>
  );
}

/** All supplies of a page printer; wraps, so many or long ones never push the card wider. */
export function MarkerList({ markers }: { markers: PrinterStatus["markers"] }) {
  const { t } = useLingui();
  if (!markers || markers.length === 0) return <span className="text-ink-2">{t`No supplies reported`}</span>;
  return (
    <ul className="flex min-w-0 flex-wrap gap-x-4 gap-y-1">
      {markers.map((marker, i) => (
        <li key={`${marker.name}-${i}`} className="min-w-0">
          <MarkerSwatch marker={marker} />
        </li>
      ))}
    </ul>
  );
}

/** The reason keywords of a page printer's state (`PrinterView.reasons`) as words; unknown keywords stay verbatim. */
export function ReasonLine({ reasons }: { reasons: string[] }) {
  const word = useReasonWord();
  if (reasons.length === 0) return null;
  return <span className="min-w-0 break-words text-small text-ink-2">{reasons.map(word).join(" · ")}</span>;
}

const HINT_LINK = "inline-flex min-h-11 items-center font-bold text-link underline underline-offset-2";

/**
 * What to do about "Not monitored": no status producer runs for the printer. For a tape printer that
 * means status discovery (SNMP) is off, which only the admin API can change today (#296); an enabled
 * page printer is unpolled only when the hub could not wire it, so an admin checks its address; a
 * printer switched off in the hub is not read at all. `linked` is false inside a card, which is itself
 * a link.
 */
export function NotMonitoredHint({ printer, page, linked }: { printer: Printer; page: boolean; linked: boolean }) {
  const { t } = useLingui();
  const admin = useSession().scope === "admin";
  let text: string;
  let link: ReactNode = null;
  if (!printer.enabled) {
    text = t`The printer is switched off in the hub. An admin can switch it on in the printer settings.`;
    link = <SettingsLink />;
  } else if (page) {
    text = t`The hub cannot read this printer's status. An admin can check its address in the printer settings.`;
    link = <SettingsLink />;
  } else {
    text = t`Status discovery is off for this printer. An admin can switch it on in the printer settings.`;
    link = <SettingsLink />;
  }
  return (
    <span className="flex min-w-0 flex-col items-start text-small text-ink-2">
      <span className="[overflow-wrap:anywhere]">{text}</span>
      {linked && admin && link}
    </span>
  );
}

function SettingsLink() {
  const { t } = useLingui();
  return (
    <Link to="/settings/printers" className={HINT_LINK}>
      {t`Open the printer settings`}
    </Link>
  );
}
