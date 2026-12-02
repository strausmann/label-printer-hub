// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { ApiError } from "../../api/client";
import { useSession } from "../../app/session";
import { useSheet } from "../sheets/api";
import { PANEL, SECTION_HEADING } from "../ui";
import type { Job } from "./api";
import { pageInfoOf, TYPE_PAGE_KINDS } from "./model";
import { usePageJobStatus } from "./pageJobText";
import { ReleaseCells, ReleaseRecordLine, releaseRecordOf } from "./ReleaseCells";
import { useTrayLabel, useTypeLabel } from "./useJobTitle";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-2">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  );
}

/** More cell numbers than this and the list starts folded: 120 of them are a screen-high column on a phone. */
const LONG_LIST = 30;

/** Cell numbers, folded behind "Show all n cells" when there are many. */
function CellNumbers({ cells }: { cells: number[] }) {
  const { t } = useLingui();
  const [open, setOpen] = useState(false);
  const folded = cells.length > LONG_LIST && !open;
  const shown = folded ? cells.slice(0, LONG_LIST) : cells;
  return (
    <span className="code break-words">
      {shown.join(", ")}
      {folded && " …"}
      {cells.length > LONG_LIST && (
        <>
          {" "}
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="font-sans text-link underline underline-offset-2">
            {open ? t`Show fewer`: plural(cells.length, { one: "Show the # cell", other: "Show all # cells" })}
          </button>
        </>
      )}
    </span>
  );
}

/** A job that stopped after cells were reserved: they may or may not have come out of the printer. */
const SETTLED_BY_HAND = new Set(["failed", "failed_restart", "cancelled"]);

/**
 * What a page job (a sheet page or a calibration page) adds to the job view: where it stands at
 * the printer, which sheet and cells it prints, and, after it stopped, the cells nobody has
 * confirmed yet with the way to settle them.
 */
export function PageJobInfo({ job, cancelRequested, printer }: { job: Job; cancelRequested: boolean; printer: ReactNode }) {
  const { t } = useLingui();
  const page = pageInfoOf(job);
  const status = usePageJobStatus(job);
  const typeLabel = useTypeLabel(page && TYPE_PAGE_KINDS.includes(page.kind) ? page.typeKey : null);
  const trayLabel = useTrayLabel(
    job.printer_id,
    page?.kind === "test_page" || page?.kind === "tray_loading_page" || page?.kind === "probe_page" ? page.tray : null,
  );
  const code = page?.kind === "sheet_page" || page?.kind === "sheet_back_page" ? page.sheetCode : null;
  // Read for every sheet page: the cells to settle after a stop, and whether the sheet still exists (#204: purged).
  const sheet = useSheet(code ?? "");
  const admin = useSession().scope === "admin";
  if (!page) return null;
  const purged = sheet.error instanceof ApiError && sheet.error.status === 404 && sheet.error.code === "sheet_not_found";
  const sheetLink = code ? (
    purged ? (
      <span>
        <span className="code font-bold">{code}</span> <span className="text-ink-2">{t`(sheet purged)`}</span>
      </span>
    ) : (
      <Link to="/sheets/$code" params={{ code }} className="code font-bold text-link underline underline-offset-2">
        {code}
      </Link>
    )
  ) : (
    "—"
  );
  const unconfirmed = (SETTLED_BY_HAND.has(job.state) ? (sheet.data?.cells ?? []) : []).filter((c) => c.state === "unconfirmed" && c.job_id === job.id).map((c) => c.cell);
  const discarded = sheet.data?.state === "discarded";
  // #298: cells the job still holds although its outcome never reached them; an admin may release them.
  const reserved = (sheet.data?.cells ?? []).filter((c) => c.state === "reserved" && c.job_id === job.id).map((c) => c.cell);
  const released = releaseRecordOf(job.result);
  const calibration = page.kind === "calibration_page";
  const probe = page.kind === "probe_page";
  const testPage = page.kind === "test_page" || page.kind === "tray_loading_page";
  const backPage = page.kind === "sheet_back_page";
  const heading = calibration
    ? t`Calibration page`
    : probe
      ? page.grid
        ? t`Measurement sheet`
        : t`Probe print`
      : page.kind === "tray_loading_page"
      ? t`Tray loading test`
      : testPage
        ? t`Test page`
        : backPage
          ? t`Sheet code on the back`
          : t`Sheet page`;

  return (
    <section aria-labelledby="page-h" className={`${PANEL} flex flex-col gap-3`}>
      <h2 id="page-h" className={SECTION_HEADING}>
        {heading}
      </h2>
      {(status || cancelRequested) && (
        <div role="status" className="flex flex-col gap-1">
          {status && <p className={`font-bold ${status.stopped ? "text-bad" : ""}`}>{status.text}</p>}
          {cancelRequested && (
            <p className="text-ink-2">{testPage || probe ? t`Asked the printer to cancel.` : t`Asked the printer to cancel. The cells are settled when it reports.`}</p>
          )}
        </div>
      )}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
        <Row label={t`Printer`}>{printer}</Row>
        {testPage ? (
          <>
            <Row label={t`Tray`}>{trayLabel ?? page.tray ?? "—"}</Row>
            <Row label={t`Paper size`}>{page.media ?? "—"}</Row>
          </>
        ) : backPage ? (
          <Row label={t`Sheet`}>{sheetLink}</Row>
        ) : calibration || probe ? (
          <>
            <Row label={t`Sheet type`}>{page.typeKey ? `${typeLabel ?? page.typeKey}${page.version === null ? "" : ` v${page.version}`}` : "—"}</Row>
            {probe && <Row label={t`Tray`}>{trayLabel ?? page.tray ?? "—"}</Row>}
          </>
        ) : (
          <>
            <Row label={t`Sheet`}>{sheetLink}</Row>
            <Row label={t`Labels`}>{page.cellCount}</Row>
            <Row label={t`Cells`}>{page.cells.length > 0 ? <CellNumbers cells={page.cells} /> : "—"}</Row>
            {page.idCell !== null && <Row label={t`Sheet code in cell`}><span className="code">{page.idCell}</span></Row>}
          </>
        )}
      </dl>
      {unconfirmed.length > 0 && code && !purged && (
        <div className="rounded-r2 border border-bad bg-sunken p-3">
          <p className="font-bold">{t`Not confirmed`}</p>
          <p><CellNumbers cells={unconfirmed} /></p>
          <p className="mt-1 text-ink-2">
            {discarded
              ? t`The sheet is discarded, so these cells cannot be settled any more.`
              : t`The printer did not say whether these labels came out. Look at the sheet and settle each cell.`}
          </p>
          <Link to="/sheets/$code" params={{ code }} className="mt-2 inline-block font-bold text-link underline underline-offset-2">
            {discarded ? t`Open the sheet` : t`Settle the cells on the sheet`}
          </Link>
        </div>
      )}
      {released && <ReleaseRecordLine record={released} />}
      {admin && reserved.length > 0 && code && !purged && (
        <ReleaseCells jobId={job.id} jobState={job.state} sheetCode={code} cells={reserved} variant="job" />
      )}
    </section>
  );
}
