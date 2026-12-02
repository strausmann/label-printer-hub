// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { ApiError } from "../../api/client";
import { useSession } from "../../app/session";
import { docsUrl } from "../../shell/docsUrl";
import { SelectField } from "../settings/controls";
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from "../ui";
import type { Printer, PrinterStatus, useTestPrint } from "./api";
import { notePrintError } from "./coverRefusals";
import { isPagePrinter, printerStopReasons, unknownKind } from "./model";
import { normalise, printErrorText } from "./printErrorText";
import { useReasonWord } from "./reasons";
import { unsupportedRoll, useRollWords } from "./roll";

/** Why the button cannot be pressed, or null. Tape printers are not refused on status: the server's preflight decides. */
function useBlockedReason(printer: Printer, status: PrinterStatus | undefined): string | null {
  const { t } = useLingui();
  const word = useReasonWord();
  const words = useRollWords();
  if (!printer.enabled) return t`Printer is disabled`;
  if (printer.paused) return t`Printer is paused`;
  if (!isPagePrinter(printer, status)) {
    // A roll the hub cannot print on (die-cut): say so before the press; the hub's 409 stays the backstop.
    const roll = unsupportedRoll(status);
    return roll ? words(roll).unsupported : null;
  }
  // A page printer has no preflight at submit time, so a status that is not a reading of it blocks.
  // No reading yet (still loading) is the same as none: pressing now would print blind.
  if (status === undefined || unknownKind(status) === "not_polled") return t`Printer status unknown`;
  if (status?.stale === true || status?.online === false) return t`Printer is not reachable`;
  // A stopped printer (cover open, toner empty …) takes the job and holds it: name the reason instead.
  if (status?.printer_state === "stopped") {
    const reasons = printerStopReasons(status).map(word).join(" · ");
    return reasons ? t`Printer is stopped: ${reasons}` : t`Printer is stopped`;
  }
  return null;
}

/**
 * The app's own words for the refusals a person can act on (so a German UI does not show the hub's English);
 * the API's detail for a type it does not know; a plain sentence when the answer carried none (a bare `HTTP 500`).
 */
function useErrorText(error: unknown): string {
  const { t, i18n } = useLingui();
  if (error instanceof ApiError) {
    switch (error.code?.split("/").pop()) {
      case "media-unknown":
        return t`The printer does not report which paper is in the tray. Set the paper size on the printer or choose another tray.`;
      case "printer-paused":
        return t`The printer is paused. Resume it, then try again.`;
      case "printer-status-unknown":
        return t`The hub cannot read this printer's status, so it cannot tell whether it is ready. An admin can check its address in the printer settings, then try again.`;
    }
    // The printer and render errors every printing route shares (#378): offline, no tape, cover open …
    const known = printErrorText(error.code, error.errorDetail, (d) => i18n._(d));
    if (known !== null) return known;
    if (!/^HTTP \d+$/.test(error.detail)) return error.detail;
  }
  return t`The test print could not be started.`;
}

export type TestPrintMutation = ReturnType<typeof useTestPrint>;

/**
 * Test print: one press on a tape printer, a tray choice in a small popover on a page printer.
 * Print scope and up; a read-only key does not see it. The answer (`TestPrintFeedback`) stays
 * under the header until the next press.
 */
export function TestPrintButton({ printer, status, mutation }: { printer: Printer; status: PrinterStatus | undefined; mutation: TestPrintMutation }) {
  const { t } = useLingui();
  const scope = useSession().scope;
  const reason = useBlockedReason(printer, status);
  const [open, setOpen] = useState(false);
  const page = isPagePrinter(printer, status);
  if (scope !== "print" && scope !== "admin") return null;
  const reasonId = `test-print-reason-${printer.id}`;
  // A refusal on the open cover escalates the cover at once, like a refused label (#376); a test page names no label.
  const send = (tray: string | null) =>
    mutation.mutate(tray, { onError: (error) => notePrintError(printer.id, "", error), onSettled: () => setOpen(false) });

  return (
    <div className="flex min-w-0 max-w-full flex-col items-start gap-1.5">
      {page ? (
        <DialogTrigger isOpen={open && reason === null} onOpenChange={setOpen}>
          <Button className={SECONDARY_BUTTON} isDisabled={reason !== null || mutation.isPending} aria-describedby={reason ? reasonId : undefined}>
            {t`Test print`}
          </Button>
          <Popover placement="bottom end" className="w-[min(20rem,calc(100vw-2rem))] rounded-r2 border border-line-strong bg-surface p-3 shadow-lg origin-(--trigger-anchor-point) data-[entering]:animate-[fadein_140ms_cubic-bezier(0.23,1,0.32,1)]">
            <Dialog aria-label={t`Test print`} className="flex flex-col gap-3 outline-none">
              <TrayChoice trays={status?.trays} pending={mutation.isPending} onPrint={send} />
            </Dialog>
          </Popover>
        </DialogTrigger>
      ) : (
        <Button className={SECONDARY_BUTTON} isDisabled={reason !== null || mutation.isPending} aria-describedby={reason ? reasonId : undefined} onPress={() => send(null)}>
          {t`Test print`}
        </Button>
      )}
      {reason && (
        <p id={reasonId} className="max-w-xs text-small text-ink-2 [overflow-wrap:anywhere]">
          {reason}
        </p>
      )}
    </div>
  );
}

/** The tape printer's address and port, or null for a page printer (its IPP address is not shown to every key). */
function tapeAddress(printer: Printer): { host: string; port: number } | null {
  const connection: Record<string, unknown> = printer.connection;
  const host = connection.host;
  const port = connection.port;
  return typeof host === "string" && host !== "" && typeof port === "number" ? { host, port } : null;
}

/** Whether a refusal says the hub could not reach the printer at all. */
function isUnreachable(error: unknown): boolean {
  const code = error instanceof ApiError ? normalise(error.code ?? "") : "";
  return code === "printer_offline" || code === "snmp_query_failed";
}

/**
 * The answer to the last press, in its own row under the header: a line while the hub checks the printer (that takes
 * a few seconds on an unreachable one), then a link to the job or the hub's own words (wrapped, never cut). A tape
 * printer that did not answer also gets its address and port and a link to the docs on connecting printers.
 */
export function TestPrintFeedback({ mutation, printer }: { mutation: TestPrintMutation; printer: Printer }) {
  const { t, i18n } = useLingui();
  const errorText = useErrorText(mutation.error);
  // Nothing at rest: an empty row would still take a gap in the page's column.
  if (!mutation.isPending && !mutation.isSuccess && !mutation.isError) return null;
  const address = mutation.isError && isUnreachable(mutation.error) ? tapeAddress(printer) : null;
  return (
    <div className="text-small [overflow-wrap:anywhere]">
      {mutation.isPending && (
        <p role="status" className="text-ink-2">
          {t`Sending the test print. The hub checks the printer first; this can take a few seconds.`}
        </p>
      )}
      {mutation.isSuccess && (
        <p role="status">
          {t`Test print sent.`}{" "}
          <Link to="/jobs/$jobId" params={{ jobId: mutation.data.job_id }} className="font-bold text-link underline underline-offset-2">
            {t`Open the job`}
          </Link>
        </p>
      )}
      {mutation.isError && (
        <div role="alert" className="flex max-w-prose flex-col gap-1 text-bad">
          <p className="m-0">{errorText}</p>
          {address && (
            <p className="m-0">
              {t`The hub got no answer from ${address.host} on port ${address.port}. Check the address in the printer settings, and that the Docker host can reach this port.`}{" "}
              <a
                href={docsUrl("install/printers", i18n.locale)}
                target="_blank"
                rel="noopener noreferrer"
                className="font-bold text-link underline underline-offset-2"
              >
                {t`How to connect a printer`}
                <span className="sr-only"> {t`(opens in a new tab)`}</span>
              </a>
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** The tray to print on: enabled trays only, the default preselected. */
function TrayChoice({ trays, pending, onPrint }: { trays: PrinterStatus["trays"]; pending: boolean; onPrint: (tray: string | null) => void }) {
  const { t } = useLingui();
  const enabled = (trays ?? []).filter((tray) => tray.enabled);
  const [picked, setPicked] = useState<string | null>(null);
  const chosen = enabled.find((tray) => tray.key === picked) ?? enabled.find((tray) => tray.is_default) ?? enabled[0];
  if (!chosen) return <p className="text-small text-ink-2">{t`The printer reports no trays.`}</p>;
  return (
    <>
      <SelectField label={t`Tray`} value={chosen.key} options={enabled.map((tray) => ({ id: tray.key, label: tray.label }))} onChange={setPicked} />
      <Button className={PRIMARY_BUTTON} isDisabled={pending} onPress={() => onPrint(chosen.key)}>
        {t`Print test page`}
      </Button>
    </>
  );
}
