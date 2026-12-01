// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { Button, Radio, RadioGroup } from "react-aria-components";
import { useSession } from "../../../app/session";
import { cellsTaken, insufficientCells, planChanged, queuedJobs } from "../../../api/errorDetail";
import { FIELD, PRIMARY_BUTTON } from "../../../shell/SignIn";
import { useSheetTypes } from "../../archive/api";
import { clampCopies, MAX_COPIES, useCart, type CartItem } from "../../lookup/cart";
import { ApiError } from "../../../api/client";
import { usePrinterStatus, type Printer } from "../../printers/api";
import { usePrinterWaiting } from "../../printers/flags";
import { describePrinter } from "../../printers/model";
import { ReasonLine } from "../../printers/PageStatus";
import { HINT, LABEL, SelectField } from "../../settings/controls";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../../ui";
import { useNextCode, usePrintSheets, useSheet, useSheetPreview, useSheets, type SheetPrintRequest, type SheetPrintResponse } from "../api";
import type { GridCell } from "../cellState";
import { SheetGrid } from "../SheetGrid";
import { SheetTypeCombobox } from "../SheetTypeCombobox";
import { typeLabel } from "../typeLabel";
import { CapacityAlert } from "./CapacityAlert";
import { plannedCellsText } from "./plannedCells";
import { usePrintDialogErrorText } from "./errors";
import { lastType } from "./lastType";
import {
  expandItems,
  fittingFirst,
  cartLink,
  freeOf,
  judgeSheet,
  MAX_ITEMS,
  isCartLine,
  pickTray,
  placementFor,
  type PrintLine,
  type Fill,
  type PlacementIn,
  type Target,
} from "./plan";
import { PartialResult, PrintResult } from "./PrintResult";
import { PrinterRow, printerWaits } from "./PrinterRow";
import { SheetPicker } from "./SheetPicker";
import { SheetPreview, ZoomToggle } from "./SheetPreview";
import { useDebounced } from "./useDebounced";

export interface SheetSectionProps {
  /** The cart lines (or the one item of an item view, or a cell printed again); every copy becomes a label. */
  items: readonly PrintLine[];
  printer: Printer;
  /** A sheet code from `/cart?sheet=<code>`. */
  preselectedSheet?: string | undefined;
  /** A tray key from `/cart?tray=<key>`; used while the printer has that tray and nothing else was chosen. */
  preselectedTray?: string | undefined;
  /** The item view: offers "Add to cart" beside the print button, to collect the item for one sheet run. */
  addToCart?: boolean;
  /**
   * Called once the hub accepted the print (202), with the lines this print took (a snapshot from the press,
   * including lines whose pages an earlier partial print already queued). The caller removes exactly those.
   */
  onAccepted?: (submitted: CartItem[]) => void;
  /**
   * Called when only some pages were queued (`502 print_interrupted`), with the copies those pages took: one entry
   * per line that lost copies, `copies` being the number queued. The caller takes exactly those out of the cart, so
   * the cart itself is what is left. Without it (the item view has no cart) the section keeps the rest by index.
   */
  onQueued?: (queued: CartItem[]) => void;
  /**
   * The item view: the number of labels of its one item, shown and edited in this section. The caller owns the number
   * (its Copies field is the same state); only when both `count` and `onCountChange` are given does the field appear.
   * The cart, whose lines carry their own copies, passes neither.
   */
  count?: number;
  onCountChange?: (n: number) => void;
}

/** A worst-case preview takes seconds to render on the server, so it is asked for only once the choices have settled. */
const PREVIEW_DEBOUNCE_MS = 400;

/** Stands in for the request while there is none: the query is off then and never sends it. */
const NO_REQUEST: SheetPrintRequest = { items: [], placements: [] };

type PrintedPages = SheetPrintResponse["pages"];
const NO_CELLS: readonly number[] = [];

type Changed = { kind: "plan"; sheets: string[] } | { kind: "cells"; sheet: string };

/**
 * The sheet branch of the print dialog (a page printer): which sheet, which cells, what the page
 * will look like, and the print. The preview is the server's: the print sends back what the preview
 * promised (`expected_cells`), and a changed plan is shown again and confirmed again.
 */
export function SheetSection({ items, printer, preselectedSheet, preselectedTray, addToCart, onAccepted, onQueued, count, onCountChange }: SheetSectionProps) {
  const { t } = useLingui();
  const status = usePrinterStatus(printer.id);
  // Archived types are asked for too: their existing sheets keep printing, only new sheets are refused.
  const types = useSheetTypes({ include_archived: true });
  const sheetsQuery = useSheets({ state: "active" });
  const linked = useSheet(preselectedSheet ?? "");
  const print = usePrintSheets(printer.id);
  const cart = useCart();

  // After a partial print only the items whose pages were not queued are previewed and printed. With a cart the
  // queued copies leave the cart, so the cart is the rest and nothing else is remembered; only the item view,
  // which has no cart, keeps the indices of the rest.
  const allItems = expandItems(items);
  const itemsKey = JSON.stringify(items.map((i) => [isCartLine(i) ? i.app : "raw", i.id, i.content_type, i.copies]));
  const [leftover, setLeftover] = useState<{ key: string; indices: number[] } | null>(null);
  const activeIdx = leftover && leftover.key === itemsKey ? leftover.indices : allItems.map((_, i) => i);
  // #277: one run prints one sheet, so the cart is not limited: the first `MAX_ITEMS` labels go in the request,
  // the server takes as many as the sheet holds, and everything else stays for the next run.
  const sentIdx = activeIdx.slice(0, MAX_ITEMS);
  const needed = activeIdx.length;
  // An archived type is offered only while one of its active sheets still has a free cell; active types come first.
  const typeList = useMemo(() => {
    const roomy = (key: string) => (sheetsQuery.data ?? []).some((s) => s.type_key === key && s.state === "active" && freeOf(s) > 0);
    const offered = (types.data ?? []).filter((x) => !x.archived_at || roomy(x.key));
    return [...offered.filter((x) => !x.archived_at), ...offered.filter((x) => x.archived_at)];
  }, [types.data, sheetsQuery.data]);

  // --- the choices; a null choice means "the default derived below" ---
  const [typeChoice, setTypeChoice] = useState<string | null>(null);
  const [targetChoice, setTargetChoice] = useState<Target | null>(null);
  const [trayChoice, setTrayChoice] = useState<string | null>(null);
  // The sheet and type the item was added to the cart for; the status line holds only while they are still the choice.
  const [addedFor, setAddedFor] = useState<string | null>(null);
  const [fillMode, setFillMode] = useState<Fill["mode"]>("first_free");
  // Chosen and skipped cells are cells of one sheet; they are read back only while that sheet is the target.
  const [cellState, setCellState] = useState<{ sheet: string; chosen: readonly number[]; skipped: readonly number[] } | null>(null);
  const [override, setOverride] = useState<{ key: string; placements: PlacementIn[] } | null>(null);
  const [zoom, setZoom] = useState<1 | 2>(1);
  const [changed, setChanged] = useState<Changed | null>(null);
  const [result, setResult] = useState<PrintedPages | null>(null);
  // Labels the last printed sheet did not take (#277): they stay for the next run.
  const [rest, setRest] = useState<number | null>(null);
  const [partial, setPartial] = useState<{ jobIds: string[]; queued: number; left: number; words: string | null } | null>(null);

  // --- the sheet of the link, if any ---
  const linkedSheet = linked.data;
  const linkedVerdict = linkedSheet ? judgeSheet(linkedSheet, linkedSheet.type_key) : null;
  const linkedUsable = linkedSheet && linkedVerdict?.kind === "ok" ? linkedSheet : null;
  const linkNote = !preselectedSheet
    ? null
    : linked.isError
      ? t`The hub does not know a sheet ${preselectedSheet}.`
      : linkedVerdict?.kind === "discarded"
        ? t`${preselectedSheet} is discarded and cannot take labels any more.`
        : linkedVerdict?.kind === "full"
          ? t`${preselectedSheet} has no free cell left.`
          : null;

  // --- type ---
  const remembered = lastType.get(printer.id);
  const rememberedType = typeList.find((x) => x.key === remembered)?.key ?? null;
  // Nothing chosen or remembered: a type that has a sheet with room, else the first.
  const typeWithRoom = typeList.find((x) => (sheetsQuery.data ?? []).some((s) => s.type_key === x.key && s.state === "active" && freeOf(s) > 0))?.key ?? null;
  // A hand-made choice holds only while its type is still offered: a sheet.updated event can take the last
  // free cell of an archived type, and the picker then stops listing it. The choice gives way to the same
  // default as when nothing was chosen, instead of keeping a type that can neither be listed nor get a new sheet.
  const choiceOffered = typeChoice !== null && typeList.some((x) => x.key === typeChoice);
  const typeKey = (choiceOffered ? typeChoice : null) ?? linkedUsable?.type_key ?? rememberedType ?? typeWithRoom ?? typeList[0]?.key ?? null;
  const type = typeList.find((x) => x.key === typeKey) ?? null;
  // The short name (vendor and code): it goes into one-line sentences ("New {name} sheet, becomes {code}") that cannot wrap.
  const typeName = type ? typeLabel(type) : (typeKey ?? "");
  // An archived type offers no new sheet: neither as target, nor as the place for a rest.
  // Asked of the complete list, not of `typeList`, which leaves out an archived type without room.
  const archivedType = !!(types.data ?? []).find((x) => x.key === typeKey)?.archived_at;

  // --- sheets of the type ---
  const usable = useMemo(
    () => (sheetsQuery.data ?? []).filter((s) => s.type_key === typeKey && s.state === "active" && freeOf(s) > 0),
    [sheetsQuery.data, typeKey],
  );
  const nextCode = useNextCode(archivedType ? null : typeKey);
  const ranked = fittingFirst(usable, needed);
  const linkedHere = linkedUsable && linkedUsable.type_key === typeKey ? linkedUsable.code : null;
  const defaultTarget: Target | null = !typeKey
    ? null
    : linkedHere
      ? { kind: "sheet", code: linkedHere }
      : ranked[0]?.fits
        ? { kind: "sheet", code: ranked[0].sheet.code }
        : archivedType
          ? ranked[0]
            ? { kind: "sheet", code: ranked[0].sheet.code }
            : null
          : sheetsQuery.isPending || types.isPending
            ? null
            : { kind: "new" };
  // A picked target counts only while it is valid for the CURRENT type, however the type came about (a choice,
  // the link, the remembered type, a type with room): a sheet must still be one of the type's sheets with a free
  // cell, a new sheet only for a type that is not archived. Anything else gives way to the default.
  const targetValid =
    targetChoice !== null && (targetChoice.kind === "sheet" ? usable.some((s) => s.code === targetChoice.code) : !archivedType);
  const target = (targetValid ? targetChoice : null) ?? defaultTarget;
  const sheetCode = target?.kind === "sheet" ? target.code : null;
  // Chosen and skipped cells belong to the sheet they were made on. When the target moves to another sheet by itself (the
  // labels no longer fit, the list changed), they are dropped for good: they are not brought back when it moves back (267-13).
  if (cellState && cellState.sheet !== sheetCode) setCellState(null);
  const mine = cellState && sheetCode !== null && cellState.sheet === sheetCode ? cellState : null;
  const chosen = mine?.chosen ?? NO_CELLS;
  const skipped = mine?.skipped ?? NO_CELLS;

  // --- tray ---
  const trays = (status.data?.trays ?? []).filter((x) => x.enabled);
  const tray = pickTray(trays, trayChoice, preselectedTray);

  // --- the request ---
  const fill: Fill = { mode: sheetCode ? fillMode : "first_free", chosen, skipped };
  // Chosen cells take one label each; a sheet with fewer free cells than labels takes what it has (#277).
  const targetSheet = usable.find((s) => s.code === sheetCode);
  const chooseLimit = Math.min(needed, targetSheet ? freeOf(targetSheet) : needed);
  const chosenReady = fill.mode !== "choose" || (chosen.length > 0 && chosen.length === chooseLimit);
  const planKey = JSON.stringify([target, typeKey, fill, needed]);
  const activeOverride = override && override.key === planKey ? override : null;
  const request: SheetPrintRequest | null =
    !target || !typeKey || needed === 0 || !chosenReady
      ? null
      : {
          items: sentIdx.map((i) => allItems[i]!),
          placements: activeOverride?.placements ?? [placementFor(target, typeKey, fill)],
          ...(tray ? { tray: tray.key } : {}),
        };
  const settled = useDebounced(request, PREVIEW_DEBOUNCE_MS);
  const preview = useSheetPreview(printer.id, settled.value ?? NO_REQUEST, settled.value !== null);
  // What the print may rely on is only a preview of the very request that is current; what is shown may be the one before it, dimmed.
  const previewData = settled.value && !preview.isPlaceholderData ? preview.data : undefined;
  const shownData = settled.value ? preview.data : undefined;

  // --- words ---
  const lineOf = (index: number): PrintLine | undefined => {
    let rest = activeIdx[index] ?? index;
    for (const line of items) {
      if (rest < line.copies) return line;
      rest -= line.copies;
    }
    return undefined;
  };
  const itemName = (index: number) => lineOf(index)?.name ?? t`An item`;
  const errorText = usePrintDialogErrorText(itemName);
  const session = useSession();
  const waitingOf = usePrinterWaiting();
  const view = describePrinter(printer, status.data, false, waitingOf(printer.id, status.data));
  const waits = printerWaits(view.kind);
  const trayLabel = tray?.label ?? "";
  const trayText = t`Tray: ${trayLabel}`;

  // --- reactions ---
  const forget = () => {
    setChanged(null);
    setOverride(null);
    // An error or a partial result belongs to the choices that were made; the result of a finished print stays.
    print.reset();
  };
  const chooseType = (key: string) => {
    lastType.set(printer.id, key);
    setTypeChoice(key);
    setTargetChoice(null);
    setCellState(null);
    forget();
  };
  const chooseTarget = (next: Target) => {
    setTargetChoice(next);
    setCellState(null);
    forget();
  };
  const addKey = JSON.stringify([target, typeKey]);
  const added = addedFor === addKey;
  const addItemsToCart = () => {
    // A raw label (a cell printed again) never goes into the cart: the cart holds integration items only.
    for (const item of items) if (isCartLine(item)) cart.add(item);
    if (typeKey) lastType.set(printer.id, typeKey);
    setAddedFor(addKey);
  };
  const toggle = (list: readonly number[], cell: number, limit = Infinity) =>
    list.includes(cell) ? list.filter((n) => n !== cell) : list.length < limit ? [...list, cell].sort((a, b) => a - b) : list;

  // A refusal answers the request it was asked for. While the debounce still holds the request before (a sheet was just
  // picked), the refusal on screen is about the sheet before: shown under the new sheet's name it offered that sheet's
  // alternatives, and a press on one was lost when the new request replaced the alert under it. Shown again once asked.
  const previewError = settled.pending ? null : preview.error;
  // #339: one preview per key at a time. The query asks again on its own (`previewRetry`); until then the wait is said in words.
  const previewWait = !previewError && preview.isFetching && preview.failureReason instanceof ApiError && preview.failureReason.code === "too-many-previews";
  const insufficient = insufficientCells(previewError);
  const otherSheets = usable.filter((s) => s.code !== sheetCode);

  function submit() {
    if (!settled.value || !previewData) return;
    const sent = settled.value;
    const planned = previewData;
    // The lines of this press: items another tab adds while the request runs are not among them.
    const submitted = [...items];
    setResult(null);
    setRest(null);
    setPartial(null);
    // Per line: how many of its expanded items are in `done` (a line is `copies` consecutive items).
    const linesOf = (done: ReadonlySet<number>): CartItem[] => {
      const lines: CartItem[] = [];
      let offset = 0;
      for (const line of submitted) {
        let count = 0;
        for (let k = offset; k < offset + line.copies; k++) if (done.has(k)) count++;
        // Only cart lines leave the cart; a raw line (a cell printed again) was never in it.
        if (count > 0 && isCartLine(line)) lines.push({ ...line, copies: count });
        offset += line.copies;
      }
      return lines;
    };
    print.mutateAsync({ ...sent, expected_cells: planned.expected_cells }).then(
      (response) => {
        // Not a per-call callback: those are dropped when the page is left while the request runs.
        setChanged(null);
        setResult(response.pages);
        const left = activeIdx.length - response.placed;
        setRest(left > 0 ? left : null);
        if (left <= 0) {
          onAccepted?.(submitted.filter(isCartLine));
          return;
        }
        // #277: the sheet took the first `placed` labels; only those leave the cart, the rest is the next run.
        const placed = new Set(activeIdx.slice(0, response.placed));
        if (onQueued) onQueued(linesOf(placed));
        else setLeftover({ key: itemsKey, indices: activeIdx.filter((i) => !placed.has(i)) });
      },
      (error: unknown) => {
        // Pages are queued in plan order: the first k pages are the ones that will print.
        const jobs = queuedJobs(error);
        if (jobs) {
          const done = new Set(
            planned.pages
              .slice(0, jobs.length)
              .flatMap((page) => page.cells.filter((c) => c.state === "new" && c.item_index !== null).map((c) => activeIdx[c.item_index!]!)),
          );
          const rest = activeIdx.filter((i) => !done.has(i));
          if (onQueued) {
            onQueued(linesOf(done));
          } else {
            setLeftover({ key: itemsKey, indices: rest });
          }
          setPartial({ jobIds: jobs, queued: done.size, left: rest.length, words: error instanceof ApiError && error.code !== "print_interrupted" ? errorText(error) : null });
          return;
        }
        // The plan moved under us: the preview is asked again (the print invalidates it) and the next press is the second confirmation.
        const plan = planChanged(error);
        if (plan) setChanged({ kind: "plan", sheets: [...new Set(plan.plan.map((p) => p.sheet))] });
        else if (cellsTaken(error)) setChanged({ kind: "cells", sheet: sheetCode ?? "" });
      },
    );
  }

  const printError = print.error;
  const changedSheet = changed?.kind === "cells" ? changed.sheet : "";
  const changedSheets = changed?.kind === "plan" ? changed.sheets.map((c) => (c === "new" ? t`a new sheet` : c)).join(", ") : "";
  const changeNote = !changed
    ? null
    : changed.kind === "cells"
      ? changedSheet
        ? t`Another computer used cells on ${changedSheet} while you were looking. Check the new plan, then confirm.`
        : t`Another computer used some of the cells while you were looking. Check the new plan, then confirm.`
      : t`Another computer changed ${changedSheets} while you were looking. Check the new plan, then confirm.`;
  // The states below are set a moment after the error arrives; their errors are never shown as plain words in between.
  const handled = !!queuedJobs(printError) || !!planChanged(printError) || !!cellsTaken(printError);
  const showPrintError = print.isError && !partial && !changed && !handled;
  const busy = print.isPending || preview.isFetching || settled.pending || preview.isPlaceholderData;
  // A read key sees the preview but may not print: say so before the press, not with a 403 after it.
  const readOnly = session.scope === "read";
  const canPrint = !!previewData && !preview.isError && !busy && needed > 0 && !readOnly;
  // #277: the sheet takes the first labels; the rest stays (in the cart, or for the next run of the item view).
  const fitPlaced = shownData?.placed ?? 0;
  const inCart = onAccepted !== undefined;
  const fitNote =
    shownData && !insufficient && fitPlaced < needed
      ? inCart
        ? t`${fitPlaced} of ${needed} labels fit on this sheet. The rest stays in the cart.`
        : t`${fitPlaced} of ${needed} labels fit on this sheet. The rest can go onto the next sheet.`
      : null;
  const restNote =
    rest === null
      ? null
      : inCart
        ? plural(rest, { one: "# label did not fit on the sheet and stays in the cart for the next sheet.", other: "# labels did not fit on the sheet and stay in the cart for the next sheet." })
        : plural(rest, { one: "# label did not fit on the sheet. The preview below plans it on the next one.", other: "# labels did not fit on the sheet. The preview below plans them on the next one." });
  const buttonText = changed ? t`Print with the new plan` : waits ? t`Add to print queue` : t`Print onto sheet`;

  // Where the labels go, in words: "5 labels → cells 2–6 on L4736-0001" (one line per sheet).
  const planned =
    onCountChange && count !== undefined && shownData && !insufficient
      ? shownData.pages
          .map((p) => ({ sheet: p.sheet_code ?? t`a new sheet`, cells: p.cells.filter((c) => c.state === "new").map((c) => c.cell) }))
          .filter((p) => p.cells.length > 0)
      : [];
  const plannedTexts = plannedCellsText(planned);

  const idleNote = needed === 0 && !result && !partial ? t`There is nothing to print yet.` : null;

  return (
    <section aria-labelledby="sheet-section-h" className={`${PANEL} flex min-w-0 flex-col gap-5`}>
      <h2 id="sheet-section-h" className={SECTION_HEADING}>{t`Print onto a sheet`}</h2>

      <PrinterRow printer={printer} status={status.data} />
      {waits && (
        <div role="alert" className="flex flex-col gap-1 rounded-r2 border border-warn bg-sunken p-3">
          <span>{t`The printer is not ready. The pages go into the print queue and print when it is ready again.`}</span>
          <ReasonLine reasons={view.reasons} />
        </div>
      )}

      {needed > 0 && (
        <>
          {onCountChange && count !== undefined && (
            <div className="flex flex-col gap-1.5">
              <label className="flex flex-col gap-1.5">
                <span className="font-bold">{t`Number of labels`}</span>
                <input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={MAX_COPIES}
                  value={count}
                  className={`${FIELD} code w-24 scroll-mb-24`}
                  onChange={(e) => onCountChange(clampCopies(Number(e.target.value)))}
                />
              </label>
              {planned.map((p, i) => {
                const cells = plannedTexts[i]!.cells;
                const sheet = p.sheet;
                return (
                  <p key={`${i}-${sheet}`} role="status" className="m-0 text-ink-2 tabular-nums [overflow-wrap:anywhere]">
                    {plural(p.cells.length, { one: `# label → cells ${cells} on ${sheet}`, other: `# labels → cells ${cells} on ${sheet}` })}
                  </p>
                );
              })}
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <SheetTypeCombobox label={t`Sheet type`} types={typeList} value={typeKey ?? ""} onChange={chooseType} />
            {tray && trays.length > 1 ? (
              <SelectField label={t`Tray`} value={tray.key} options={trays.map((x) => ({ id: x.key, label: x.label }))} onChange={setTrayChoice} />
            ) : tray ? (
              <p className={`${HINT} self-end`}>{trayText}</p>
            ) : (
              <p className={`${HINT} self-end`}>{t`The printer chooses the tray itself.`}</p>
            )}
          </div>

          {typeKey && (
            <SheetPicker
              typeKey={typeKey}
              typeLabel={typeName}
              sheets={usable}
              needed={needed}
              value={target}
              onChange={chooseTarget}
              newCode={nextCode.data?.code ?? null}
              allowNew={!archivedType}
            />
          )}
          {archivedType && (
            <p className={`${HINT} m-0`}>{t`This sheet type is archived. It offers no new sheets, but the sheets you have keep printing.`}</p>
          )}
          {linkNote && <p role="alert" className="text-small font-bold">{linkNote}</p>}

          {sheetCode && (
            <RadioGroup
              value={fillMode}
              onChange={(v) => {
                setFillMode(v as Fill["mode"]);
                forget();
              }}
              className="flex flex-col gap-1"
            >
              <span className={LABEL}>{t`Cells`}</span>
              <div className="flex flex-wrap gap-x-5">
                <FillOption value="first_free" label={t`First free cells`} />
                <FillOption value="choose" label={t`Choose cells`} />
              </div>
            </RadioGroup>
          )}

          {sheetCode && fillMode === "choose" && (
            <ChooseCells code={sheetCode} chosen={chosen} needed={chooseLimit} labels={needed} onToggle={(cell) => setCellState({ sheet: sheetCode, chosen: toggle(chosen, cell, chooseLimit), skipped })} />
          )}
        </>
      )}

      {idleNote && <p className="text-ink-2">{idleNote}</p>}

      {request && (
        <section aria-labelledby="sheet-preview-h" className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="sheet-preview-h" className="font-bold">{t`Preview`}</h3>
            {/* On a phone the skip view of one page already is the tap-size view: a 200 % switch would promise more than it does. */}
            {shownData && <ZoomToggle zoom={zoom} onChange={setZoom} className={shownData.pages.length === 1 && sheetCode && fillMode === "first_free" && !activeOverride ? "max-sm:hidden" : ""} />}
          </div>
          {insufficient && target && typeKey ? (
            <CapacityAlert
              needed={needed}
              capacity={insufficient.capacity}
              target={target}
              typeKey={typeKey}
              fill={fill}
              others={otherSheets}
              onChoose={(choice) => {
                // A sheet with room replaces the target (one sheet per run, #277).
                if (choice.target) chooseTarget(choice.target);
                else setOverride({ key: planKey, placements: choice.placements });
              }}
            />
          ) : previewError ? (
            <div className="flex flex-wrap items-center gap-3">
              <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">{errorText(previewError)}</p>
              {previewError instanceof ApiError && previewError.code === "too-many-previews" && (
                <Button className={SECONDARY_BUTTON} onPress={() => void preview.refetch()}>
                  {t`Try again`}
                </Button>
              )}
            </div>
          ) : null}
          {fitNote && <p role="status" className="font-bold [overflow-wrap:anywhere]">{fitNote}</p>}
          {busy && !previewError && (
            <p role="status" className="text-ink-2 [overflow-wrap:anywhere]">
              {previewWait ? t`Too many previews at once. The preview updates in a moment.` : shownData ? t`Updating the preview…` : t`Drawing the sheet…`}
            </p>
          )}
          {shownData && !insufficient && (
            <div aria-busy={busy} className={busy ? "opacity-60 transition-opacity duration-150" : "transition-opacity duration-150"}>
              <SheetPreview
                data={shownData}
                itemName={itemName}
                zoom={zoom}
                skipped={skipped}
                onToggleSkip={sheetCode && fillMode === "first_free" && !activeOverride ? (cell) => { setCellState({ sheet: sheetCode, chosen, skipped: toggle(skipped, cell) }); forget(); } : undefined}
              />
            </div>
          )}
        </section>
      )}

      {changeNote && <p role="alert" className="font-bold [overflow-wrap:anywhere]">{changeNote}</p>}
      {partial && <PartialResult jobIds={partial.jobIds} queued={partial.queued} left={partial.left} inCart={onAccepted !== undefined} words={partial.words} />}
      {showPrintError && <p role="alert" className="[overflow-wrap:anywhere]">{errorText(printError)}</p>}
      {result && <PrintResult pages={result} printerId={printer.id} />}
      {result && restNote && <p role="status" className="font-bold">{restNote}</p>}

      {needed > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            <Button className={`${PRIMARY_BUTTON} max-sm:w-full`} isDisabled={!canPrint} onPress={submit}>
              {buttonText}
            </Button>
            {addToCart && (
              <Button className={`${SECONDARY_BUTTON} max-sm:w-full`} aria-describedby="sheet-section-h" isDisabled={!target} onPress={addItemsToCart}>
                {t`Add to cart`}
              </Button>
            )}
          </div>
          {addToCart && added && (
            <p role="status" className="m-0">
              {t`Added to the cart.`}{" "}
              <Link {...cartLink(target, tray?.key ?? null, trays.length)} className="text-link underline underline-offset-2">
                {t`Open cart`}
              </Link>
            </p>
          )}
          {readOnly && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
        </div>
      )}
    </section>
  );
}

const RADIO =
  "group flex min-h-11 cursor-pointer items-center gap-2 rounded-r2 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/** A radio with a visible ring and dot: the choice is never only a label. */
function FillOption({ value, label }: { value: Fill["mode"]; label: string }) {
  return (
    <Radio value={value} className={RADIO}>
      <span
        aria-hidden="true"
        className="flex size-5 shrink-0 items-center justify-center rounded-full border-2 border-line-strong bg-sunken group-data-[selected]:border-accent"
      >
        <span className="size-2.5 scale-0 rounded-full bg-accent transition-transform duration-150 ease-out group-data-[selected]:scale-100" />
      </span>
      {label}
    </Radio>
  );
}

/** The sheet's own cells to pick from: free ones can be chosen, the ones chosen read as new. */
function ChooseCells({ code, chosen, needed, labels, onToggle }: { code: string; chosen: readonly number[]; needed: number; labels: number; onToggle: (cell: number) => void }) {
  const { t } = useLingui();
  const sheet = useSheet(code);
  const cells: GridCell[] = useMemo(() => {
    const own = (sheet.data?.cells ?? []).map((c) => ({ cell: c.cell, state: c.state, ...(c.purpose ? { purpose: c.purpose } : {}) }));
    return [...own, ...chosen.map((cell) => ({ cell, state: "new" as const }))];
  }, [sheet.data, chosen]);
  if (!sheet.data) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  const count = chosen.length;
  const free = freeOf(sheet.data);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {free < labels && (
        <p role="status" className="font-bold">
          {t`${code} has ${free} free cells: choose them for the first ${free} of ${labels} labels. The rest goes onto the next sheet.`}
        </p>
      )}
      <p className="font-bold tabular-nums">{t`${count} of ${needed} cells chosen`}</p>
      <SheetGrid
        geometry={sheet.data.geometry}
        cells={cells}
        mode="select"
        label={code}
        onToggle={onToggle}
        selectable={(c) => c.state === "free" || c.state === "new"}
      />
    </div>
  );
}
