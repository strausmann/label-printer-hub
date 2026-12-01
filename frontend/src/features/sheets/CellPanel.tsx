// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState, type ReactNode, type Ref } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { CloseIcon, ExternalIcon, PrintersIcon } from "../../shell/icons";
import { Badge } from "../archive/fields";
import { isLookupApp, safeHref, useAppName, useContentTypeLabel } from "../lookup/apps";
import type { ContentType } from "../lookup/cart";
import { PrinterPicker, usePrinterChoice } from "../lookup/PrinterPicker";
import { usePrinters, usePrinterStatuses } from "../printers/api";
import { ModalDialog } from "../settings/controls";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { useCellLabel, useCellPreview, type CellLabelRead } from "./api";
import { cellStateWord, type Translate } from "./cellState";
import { cellKind, codeWithheld, printLineOf } from "./cellRecord";
import type { PrintLine } from "./print/plan";
import { SheetSection } from "./print/SheetSection";

type CellRead = components["schemas"]["CellRead"];

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid min-w-0 grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3">
      <dt className="text-ink-2">
        {label}
        <span className="sr-only">: </span>
      </dt>
      <dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

function When({ iso }: { iso: string }) {
  const { i18n } = useLingui();
  return <time dateTime={iso}>{new Date(iso).toLocaleString(i18n.locale, { dateStyle: "medium", timeStyle: "short" })}</time>;
}

/** "Printed 19 Nov 2026, 10:42 · job" — the time the cell turned used and the job that printed it, when the key may see it. */
function Printed({ cell, printedAt }: { cell: CellRead; printedAt: string | null }) {
  const { t } = useLingui();
  return (
    <>
      {printedAt ? <When iso={printedAt} /> : t`not recorded`}
      {cell.job_id ? (
        <>
          {" · "}
          <Link to="/jobs/$jobId" params={{ jobId: cell.job_id }} className="text-link underline underline-offset-2">
            {t`job`}
          </Link>
        </>
      ) : null}
    </>
  );
}

/** Why the drawing is missing, in words; `retry` draws again where that can help. */
function PreviewProblem({ error, retry }: { error: unknown; retry: () => void }) {
  const { t } = useLingui();
  const code = error instanceof ApiError ? error.code : null;
  const status = error instanceof ApiError ? error.status : 0;
  if (code === "cell_preview_unavailable" || status === 422) {
    return <p className="text-small">{t`This label cannot be drawn any more: what was stored no longer fits a layout this hub can draw. It was printed as it was then.`}</p>;
  }
  const words =
    status === 504
      ? t`Drawing the label took too long.`
      : status === 503 || status === 429
        ? t`The hub is busy drawing other labels.`
        : t`The label could not be drawn.`;
  return (
    <div className="flex flex-col items-start gap-2">
      <p className="text-small">{words}</p>
      <Button onPress={retry} className={SECONDARY_BUTTON}>
        {t`Draw it again`}
      </Button>
    </div>
  );
}

/** The stored label drawn now, at the cell's shape: the box holds the shape while it loads, so nothing jumps. */
function Drawing({ code, cell, stamp, aspect }: { code: string; cell: number; stamp: string | null; aspect: number }) {
  const { t } = useLingui();
  const preview = useCellPreview(code, cell, stamp);
  return (
    <figure className="m-0 flex flex-col gap-2">
      <div className="flex items-center justify-center rounded-r2 border border-line bg-white p-3" style={{ aspectRatio: `${aspect}` }}>
        {preview.data ? (
          <img src={preview.data} alt={t`The label on cell ${cell}`} className="block max-h-full max-w-full object-contain" />
        ) : preview.isError ? (
          <div className="text-ink">
            <PreviewProblem error={preview.error} retry={() => void preview.refetch()} />
          </div>
        ) : (
          <p role="status" className="text-small text-ink-2">
            {t`Drawing the label…`}
          </p>
        )}
      </div>
      <figcaption className="text-small text-ink-2">{t`Drawn now from what was stored when the cell was reserved. No image is kept.`}</figcaption>
    </figure>
  );
}

/** The panel of a cell that has a stored label: the drawing, the facts and the actions. */
function Recorded({
  code,
  cell,
  aspect,
  canPrint,
  onPrintAgain,
}: {
  code: string;
  cell: CellRead;
  aspect: number;
  canPrint: boolean;
  onPrintAgain: (line: PrintLine) => void;
}) {
  const { t, i18n } = useLingui();
  const translate: Translate = (d) => i18n._(d);
  const appName = useAppName();
  const contentLabel = useContentTypeLabel();
  const read = useCellLabel(code, cell.cell);
  const answer: CellLabelRead | undefined = read.data;
  const label = answer?.label ?? null;
  const source = label?.source ?? cell.source;
  const sourceName = isLookupApp(source) ? appName(source) : source;
  const ref = label?.ref ?? cell.ref;
  const purpose = label?.purpose ?? cell.purpose;
  const href = safeHref(answer?.url);
  const contentType = (label?.content_type ?? cell.summary?.content_type ?? "") as ContentType;
  const printedAt = answer?.printed_at ?? cell.printed_at ?? null;
  const line = label ? printLineOf(label, cell.cell) : null;
  const withheld = label !== null && line !== null && codeWithheld(label, line);
  return (
    <>
      <Drawing code={code} cell={cell.cell} stamp={cell.printed_at ?? cell.updated_at} aspect={aspect} />
      <dl className="m-0 flex flex-col gap-1.5 text-small">
        <Fact label={t`Item`}>
          {/* An integration item by its app and ref (M13); any other label by its ref alone, else by its source. */}
          <span className="font-bold">{isLookupApp(source) ? (ref ? `${sourceName} · ${ref}` : sourceName) : (ref ?? sourceName)}</span>
        </Fact>
        {purpose ? <Fact label={t`Purpose`}>{purpose}</Fact> : null}
        <Fact label={cell.state === "used" ? t`Printed` : t`State`}>
          {cell.state === "used" ? <Printed cell={cell} printedAt={printedAt} /> : cellStateWord(cell.state, translate)}
        </Fact>
        {contentType ? <Fact label={t`Content`}>{contentLabel(contentType)}</Fact> : null}
      </dl>
      {read.isError ? (
        <div className="flex flex-col items-start gap-2">
          <p className="text-small">{t`What was printed on this cell could not be read.`}</p>
          <Button onPress={() => void read.refetch()} className={SECONDARY_BUTTON}>
            {t`Try again`}
          </Button>
        </div>
      ) : null}
      {canPrint || href ? (
        <div className="flex flex-wrap gap-3">
          {canPrint ? (
            <Button
              isDisabled={!line || withheld}
              aria-describedby={withheld ? `cell-withheld-${cell.cell}` : undefined}
              onPress={() => line && onPrintAgain(line)}
              className={`${PRIMARY_BUTTON} gap-2`}
            >
              <PrintersIcon width={18} height={18} />
              {t`Print again`}
            </Button>
          ) : null}
          {href ? (
            <a href={href} target="_blank" rel="noopener noreferrer" className={`${SECONDARY_BUTTON} gap-2 no-underline`}>
              <ExternalIcon width={18} height={18} />
              {t`Open in ${sourceName}`}
            </a>
          ) : null}
        </div>
      ) : null}
      {canPrint && withheld ? (
        <p id={`cell-withheld-${cell.cell}`} className="text-small text-ink-2">
          {t`The code on this label names an address the hub keeps from your key, so only an admin key can print it again.`}
        </p>
      ) : null}
      {answer && !href && isLookupApp(source) ? (
        <p className="text-small text-ink-2">{t`"Open in" appears once a public web address is set for ${sourceName}.`}</p>
      ) : null}
    </>
  );
}

export interface CellPanelProps {
  code: string;
  /** The cell as the sheet answer holds it; a free cell has no panel. */
  cell: CellRead;
  /** Width over height of a label of the sheet: the drawing keeps the cell's shape. */
  aspect: number;
  /** A print or admin key: "Print again" is offered. */
  canPrint: boolean;
  onClose: () => void;
  onPrintAgain: (line: PrintLine) => void;
  headingRef?: Ref<HTMLHeadingElement>;
  /**
   * Further sections below the cell's own, for actions on the cell that other features bring (for example releasing
   * the cells of a failed page job, #298).
   */
  children?: ReactNode;
}

/**
 * What is on one cell (#248, M13). It reads the stored label and draws it only once opened: the sheet page itself
 * never renders. Old cells say "not recorded"; hand marks and the sheet's own code say so instead of a drawing.
 */
export function CellPanel({ code, cell, aspect, canPrint, onClose, onPrintAgain, headingRef, children }: CellPanelProps) {
  const { t, i18n } = useLingui();
  const translate: Translate = (d) => i18n._(d);
  const kind = cellKind(cell);
  const n = cell.cell;
  const headingId = `cell-panel-${n}`;
  return (
    <section aria-labelledby={headingId} className={`${PANEL} flex min-w-0 flex-col gap-4 p-5`}>
      <div className="flex items-start gap-2">
        <h2 id={headingId} ref={headingRef} tabIndex={-1} className={`${SECTION_HEADING} min-w-0 flex-1 outline-none`}>
          {t`Cell ${n}`}
        </h2>
        <Button
          onPress={onClose}
          aria-label={t`Close the cell`}
          className="press -mt-2 -mr-2 flex size-11 shrink-0 items-center justify-center rounded-r2 text-ink-2 hover:bg-sunken hover:text-ink data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
        >
          <CloseIcon width={20} height={20} />
        </Button>
      </div>

      {kind === "recorded" ? <Recorded code={code} cell={cell} aspect={aspect} canPrint={canPrint} onPrintAgain={onPrintAgain} /> : null}

      {kind === "not-recorded" ? (
        <>
          <span>
            <Badge>{t({ message: "Not recorded", context: "cell content" })}</Badge>
          </span>
          <p>{t`This cell was printed before Labelyard 1.8.0. The hub did not keep what was printed on it, so there is nothing to show or print again.`}</p>
          <dl className="m-0 flex flex-col gap-1.5 text-small">
            <Fact label={t`State`}>{cellStateWord(cell.state, translate)}</Fact>
            {cell.purpose ? <Fact label={t`Purpose`}>{cell.purpose}</Fact> : null}
            <Fact label={t`Printed`}>
              <Printed cell={cell} printedAt={cell.printed_at ?? null} />
            </Fact>
          </dl>
          {canPrint ? (
            <span>
              <Button isDisabled className={PRIMARY_BUTTON}>
                {t`Print again`}
              </Button>
            </span>
          ) : null}
        </>
      ) : null}

      {kind === "hand" ? (
        <>
          <span>
            <Badge>{t({ message: "Marked by hand", context: "cell content" })}</Badge>
          </span>
          <p>{t`Someone marked this cell as used by hand. Labelyard did not print it, so there is no label to show.`}</p>
          <dl className="m-0 flex flex-col gap-1.5 text-small">
            {cell.purpose ? <Fact label={t`Purpose`}>{cell.purpose}</Fact> : null}
            {cell.updated_at ? (
              <Fact label={t`Marked`}>
                <When iso={cell.updated_at} />
              </Fact>
            ) : null}
          </dl>
        </>
      ) : null}

      {kind === "sheet-code" ? (
        <>
          <span>
            <Badge>{t({ message: "Sheet code", context: "cell content" })}</Badge>
          </span>
          <p>{t`This cell holds the code of the sheet itself. The hub prints it so the sheet can be scanned and found again.`}</p>
        </>
      ) : null}

      {children}
    </section>
  );
}

/**
 * "Print again" (#248): the print dialog of a sheet with the one label in it, the sheet it came from chosen. Only page
 * printers print onto sheets, so only they are offered.
 */
export function PrintAgainDialog({ line, cell, code, onClose }: { line: PrintLine | null; cell: number | null; code: string; onClose: () => void }) {
  const { t } = useLingui();
  const printers = usePrinters();
  const pages = (printers.data ?? []).filter((p) => p.enabled && p.backend === "ipp");
  const statuses = usePrinterStatuses(pages);
  const { usable, selected, choose } = usePrinterChoice(pages, statuses);
  const [count, setCount] = useState(1);
  const shown = line ? { ...line, copies: count } : null;
  return (
    <ModalDialog title={cell !== null ? t`Print cell ${cell} again` : ""} isOpen={line !== null} onClose={onClose} wide>
      {shown ? (
        <div className="flex flex-col gap-4">
          <p className="text-ink-2 [overflow-wrap:anywhere]">{t`The label as it was stored: ${shown.name}.`}</p>
          {usable.length === 0 && !printers.isPending ? (
            <p>{t`No page printer is set up. Labels on sheets print on a page printer.`}</p>
          ) : (
            <PrinterPicker printers={usable} value={selected?.id ?? null} onChange={choose} loading={printers.isPending} statuses={statuses} />
          )}
          {selected ? <SheetSection items={[shown]} printer={selected} preselectedSheet={code} count={count} onCountChange={setCount} /> : null}
        </div>
      ) : null}
    </ModalDialog>
  );
}
