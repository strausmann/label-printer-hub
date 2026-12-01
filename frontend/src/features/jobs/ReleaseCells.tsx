// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { ModalDialog } from "../settings/controls";
import { PRIMARY_BUTTON, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { useJob, useReleaseCells, type CellsReleased } from "./api";

/** Job states in which the job may still be running: the hub decides, the words only warn. */
const MAY_RUN = new Set(["queued", "printing"]);

/** What `result.cells_released` holds once an admin released the cells (#298). */
export interface ReleaseRecord {
  by: string;
  at: string;
  freed: number[];
  unconfirmed: number[];
  used: number[];
}

const numbers = (value: unknown): number[] => (Array.isArray(value) ? value.filter((n): n is number => typeof n === "number") : []);

/** The record of a release on the job, or null. Values of the wrong shape count as missing. */
export function releaseRecordOf(result: Record<string, unknown> | null | undefined): ReleaseRecord | null {
  const raw = result?.cells_released;
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.by !== "string" || typeof r.at !== "string") return null;
  return { by: r.by, at: r.at, freed: numbers(r.freed), unconfirmed: numbers(r.unconfirmed), used: numbers(r.used) };
}

/** "Freed 4, 5 · unconfirmed 6": what a release did to the cells, the empty parts left out. */
function useOutcomeLine(): (o: Pick<CellsReleased, "freed" | "unconfirmed" | "used">) => string {
  const { t } = useLingui();
  return (o) => {
    const parts: string[] = [];
    if (o.freed.length) parts.push(t`freed ${o.freed.join(", ")}`);
    if (o.unconfirmed.length) parts.push(t`unconfirmed ${o.unconfirmed.join(", ")}`);
    if (o.used.length) parts.push(t`used ${o.used.join(", ")}`);
    const line = parts.join(" · ");
    return line.charAt(0).toUpperCase() + line.slice(1);
  };
}

/** The release as the job keeps it: who, when and what the cells became. */
export function ReleaseRecordLine({ record }: { record: ReleaseRecord }) {
  const { t, i18n } = useLingui();
  const outcome = useOutcomeLine()(record);
  const when = new Date(record.at).toLocaleString(i18n.locale, { dateStyle: "medium", timeStyle: "short" });
  const by = record.by;
  return (
    <p className="text-small text-ink-2 [overflow-wrap:anywhere]">
      {t`Cells released by ${by} on ${when}.`} {outcome}
    </p>
  );
}

function useReleaseError(): (error: unknown) => string {
  const { t } = useLingui();
  return (error) => {
    const code = error instanceof ApiError ? error.code : null;
    if (code === "job_running") return t`The job is still running. Its cells are settled when it ends.`;
    if (code === "job_pending") return t`A print is being sent to the printer right now and may own these cells. Try again in a moment.`;
    if (code === "job_not_found") return t`This job and its cells are gone already.`;
    if (error instanceof ApiError && error.status === 403) return t`Only an admin can release cells.`;
    return t`The cells could not be released.`;
  };
}

export interface ReleaseCellsProps {
  jobId: string;
  /** The job's state as last read; null when the job has no row any more. Only the wording depends on it. */
  jobState: string | null;
  sheetCode: string;
  /** The cells of the sheet still `reserved` for this job. */
  cells: number[];
  /** "panel": inside the cell panel of a sheet (a sub-section); "job": a section of its own in the job view. */
  variant: "job" | "panel";
}

/**
 * Releasing the cells of a page job that is not running (#298, admin only). The confirmation names the cells; the hub
 * decides what each becomes, so the words promise only the rule: nothing that may have printed is freed.
 */
export function ReleaseCells({ jobId, jobState, sheetCode, cells, variant }: ReleaseCellsProps) {
  const { t } = useLingui();
  const [open, setOpen] = useState(false);
  const release = useReleaseCells(sheetCode);
  const errorText = useReleaseError();
  const outcomeLine = useOutcomeLine();
  const count = cells.length;
  const list = cells.join(", ");
  const mayRun = jobState !== null && MAY_RUN.has(jobState);
  const headingId = `release-${variant}-${jobId}`;

  function close() {
    if (!release.isSuccess) release.reset();
    setOpen(false);
  }

  const done = release.data;
  return (
    <section aria-labelledby={headingId} className={variant === "job" ? "flex flex-col gap-2 rounded-r2 border border-line bg-sunken p-3" : "flex flex-col gap-2 border-t border-line pt-4"}>
      <h3 id={headingId} className={variant === "job" ? "font-bold" : SECTION_HEADING}>
        {t`Release the cells`}
      </h3>
      {done ? (
        <p role="status">{outcomeLine(done) || t`Nothing was reserved any more.`}</p>
      ) : (
        <>
          <p>
            {mayRun
              ? plural(count, {
                  one: `The job still says it is running and holds cell ${list} on this sheet. Release it only if the job is stuck: the hub refuses while its queue still runs the job.`,
                  other: "The job still says it is running and holds # cells on this sheet. Release them only if the job is stuck: the hub refuses while its queue still runs the job.",
                })
              : plural(count, {
                  one: `The job ended without settling cell ${list}.`,
                  other: "The job ended without settling # cells.",
                })}
          </p>
          <span>
            <Button onPress={() => setOpen(true)} className={SECONDARY_BUTTON}>
              {t`Release the cells`}
            </Button>
          </span>
        </>
      )}
      <ModalDialog title={t`Release the cells`} isOpen={open} onClose={close} alert>
        <p className="[overflow-wrap:anywhere]">
          {plural(count, {
            one: `Release cell ${list} on sheet ${sheetCode}?`,
            other: `Release cells ${list} on sheet ${sheetCode}?`,
          })}
        </p>
        <p className="text-ink-2">{t`A cell that may have printed becomes unconfirmed: look at the sheet and settle it. Only a cell that certainly did not print is freed. The release is recorded on the job.`}</p>
        {release.isError ? (
          <p role="alert" className="font-bold text-bad">
            {errorText(release.error)}
          </p>
        ) : null}
        {/* The buttons stay in reach when the cell list is long or the keyboard shortens the screen. */}
        <div className="sticky -bottom-6 -mx-6 -mb-6 flex flex-wrap gap-3 border-t border-line bg-surface px-6 pt-3 pb-[calc(1.5rem+env(safe-area-inset-bottom,0px))]">
          <Button isDisabled={release.isPending} onPress={() => release.mutate(jobId, { onSuccess: () => setOpen(false) })} className={PRIMARY_BUTTON}>
            {t`Release`}
          </Button>
          <Button onPress={close} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
        </div>
      </ModalDialog>
    </section>
  );
}

/**
 * The release in the panel of a reserved cell on a sheet: it offers the cells of that cell's job. The job is read for
 * the wording only; a job without a row any more (404) still has its cells released.
 */
export function ReleaseCellsOfJob({ jobId, sheetCode, cells }: { jobId: string; sheetCode: string; cells: number[] }) {
  const job = useJob(jobId);
  if (job.isPending) return null;
  const state = job.data?.state ?? null;
  return <ReleaseCells jobId={jobId} jobState={state} sheetCode={sheetCode} cells={cells} variant="panel" />;
}
