// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { getRouteApi, useNavigate } from "@tanstack/react-router";
import { NoTypesInstalled } from "../archive/NoTypesInstalled";
import { ProbePrintDialog } from "../archive/ProbePrintDialog";
import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from "react";
import { Button, Tab, TabList, TabPanel, Tabs } from "react-aria-components";
import { ApiError } from "../../api/client";
import { useSession } from "../../app/session";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { useSheetTypes, type SheetTypeRead } from "../archive/api";
import { usePrinters, usePrinterStatus, type Printer, type PrinterStatus } from "../printers/api";
import { PrinterRow } from "../sheets/print/PrinterRow";
import { HINT, ModalDialog, SelectField, TextInput } from "../settings/controls";
import { SheetTypeCombobox } from "../sheets/SheetTypeCombobox";
import { typeLabelWithKey } from "../sheets/typeLabel";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import {
  calibrationPdfUrl,
  useCalibration,
  useCalibrationScale,
  useCapabilities,
  usePrintCalibrationPage,
  type CheckSheetMode,
  useResetCalibration,
  useSaveCalibration,
  type CalibrationRead,
} from "./api";
import { CalibrationSchematic, GapCrossing } from "./CalibrationSchematic";
import { CalibrationPageNotes, CheckPrintDialog } from "./CheckPrintDialog";
import { useCalibrationErrorText, useValueNames } from "./errors";
import { parseNumber, preselectTray, trayWarnings, usableTypes } from "./model";
import { PrintResult } from "./PrintResult";
import { ReadingGuide } from "./guide/ReadingGuide";
import { StillOff } from "./guide/StillOff";
import { ReadingsHelper, type FittedFrom } from "./ReadingsHelper";
import { HistoryPanel } from "./HistoryPanel";
import { TypeLog } from "../archive/TypeLog";
import { CALIBRATION_TABS, type CalibrationTab } from "./tabs";

const calibrationApi = getRouteApi("/calibration");

/** A tab of the page, as the type detail draws them (mockups M7, M8). */
const TAB =
  "-mb-px inline-flex min-h-11 cursor-pointer items-center whitespace-nowrap border-b-2 border-transparent px-3 font-bold text-ink-2 transition-colors duration-150 data-[selected]:border-accent data-[selected]:text-ink data-[focus-visible]:outline-3 data-[focus-visible]:-outline-offset-3 data-[focus-visible]:outline-link [@media(hover:hover)]:hover:text-ink";
/** Print, readings and result keep their state (a print in flight, typed readings) while another tab is open. */
const PANEL_TAB = "flex min-w-0 flex-col gap-6 rounded-r2 data-[inert]:hidden data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

type MeasuredOn = { type_key: string; version: number };
/** Values that came from a fit: the type version, the print and the readings they were fitted from (design 7.4). */
type Fit = FittedFrom;

const FIELDS = ["offset_x_mm", "offset_y_mm", "scale_x", "scale_y", "rotation_deg"] as const;
type Field = (typeof FIELDS)[number];
type Draft = Record<Field, string>;

const IDENTITY: Record<Field, number> = { offset_x_mm: 0, offset_y_mm: 0, scale_x: 1, scale_y: 1, rotation_deg: 0 };

const hasValues = (row: CalibrationRead | undefined): boolean => !!row && FIELDS.some((f) => row[f] != null);


function useNumberText(): (n: number) => string {
  const { i18n } = useLingui();
  return (n) => new Intl.NumberFormat(i18n.locale, { maximumFractionDigits: 6, useGrouping: false }).format(n);
}

function draftOf(row: CalibrationRead | undefined, text: (n: number) => string): Draft {
  const d = {} as Draft;
  for (const f of FIELDS) d[f] = text(row?.[f] ?? IDENTITY[f]);
  return d;
}

export function CalibrationPage() {
  const { t } = useLingui();
  const search = calibrationApi.useSearch();
  const navigate = useNavigate();
  const printers = usePrinters();
  const pagePrinters = useMemo(() => (printers.data ?? []).filter((p) => p.backend === "ipp" && p.enabled), [printers.data]);
  const printer = pagePrinters.find((p) => p.id === search.printer) ?? pagePrinters[0];
  const calibration = useCalibration(printer?.id ?? "");
  const capabilities = useCapabilities(printer?.id ?? "");
  const trays = useMemo(() => {
    const labels = new Map((capabilities.data?.trays ?? []).map((x) => [x.key, x.label]));
    return (calibration.data ?? []).map((row) => ({ key: row.tray, label: labels.get(row.tray) ?? row.tray }));
  }, [calibration.data, capabilities.data]);
  const defaultTray = capabilities.data?.trays?.find((x) => x.is_default && trays.some((y) => y.key === x.key))?.key;
  // The tray sheets last printed from is the one to calibrate (#344), and only the printer's own answer says which it is:
  // a status held in the cache may be minutes old, so it is asked again before a tray is chosen.
  const status = usePrinterStatus(printer?.id ?? "", printer !== undefined, { staleTime: 0, refetchOnMount: "always", retry: false });
  // Only while no tray is named in the address. Once the address names one, a refetch (after a print) changes nothing here.
  const choosing = !trays.some((x) => x.key === search.tray) && trays.length > 0 && status.fetchStatus === "fetching";
  const tray = choosing
    ? undefined
    : preselectTray({ address: search.tray, lastSheet: status.isError ? null : (status.data?.last_sheet_tray ?? null), defaultKey: defaultTray, trays });

  // The address always names what the page shows, so a copied link opens the same tray.
  useEffect(() => {
    if (!printer || choosing || (calibration.isSuccess && !tray)) return;
    if (search.printer !== printer.id || (tray && search.tray !== tray)) {
      void navigate({ to: "/calibration", search: { printer: printer.id, tray, type: search.type, view: search.view }, replace: true });
    }
  }, [printer, tray, choosing, calibration.isSuccess, search.printer, search.tray, search.type, search.view, navigate]);

  // The chosen sheet type belongs to the page, not to one tray: all three keep it in the address.
  const choosePrinter = (id: string) => void navigate({ to: "/calibration", search: { printer: id, tray: undefined, type: search.type, view: search.view }, replace: true });
  const chooseTray = (key: string) => void navigate({ to: "/calibration", search: { printer: printer?.id, tray: key, type: search.type, view: search.view }, replace: true });
  const printerId = printer?.id;
  const chooseType = useCallback(
    (key: string | undefined) => void navigate({ to: "/calibration", search: { printer: printerId, tray, type: key, view: search.view }, replace: true }),
    [navigate, printerId, tray, search.view],
  );
  // A tab change is a step of its own, as on the sheet archive: Back opens the tab before. The choices above only say
  // what the page already shows, so they replace the entry.
  const chooseTab = (next: CalibrationTab) => void navigate({ to: "/calibration", search: { printer: printerId, tray, type: search.type, view: next } });

  // The sheet type belongs to the page head (mockups M7, M8): every tab works on it.
  const types = useSheetTypes();
  const usable = useMemo(() => usableTypes(types.data ?? []), [types.data]);
  const type: SheetTypeRead | undefined = usable.find((x) => x.key === search.type) ?? usable[0];
  // The address always names what the page shows: a type that is gone, archived or too small is taken out of it.
  const unknownChoice = types.isSuccess && search.type !== undefined && !usable.some((x) => x.key === search.type);
  useEffect(() => {
    if (unknownChoice) chooseType(undefined);
  }, [unknownChoice, chooseType]);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-title font-bold">{t`Calibration`}</h1>
        <p className="mt-1 mb-0 max-w-prose text-ink-2">
          {t`Print a test page, read how far the ink landed from each crossing, and save the correction for this printer and tray.`}
        </p>
      </div>

      {printers.isPending ? (
        <p role="status" className="text-ink-2">{t`Loading…`}</p>
      ) : printers.isError ? (
        <p role="alert" className="text-bad">{t`The printers could not be loaded.`}</p>
      ) : !printer ? (
        <p className={PANEL}>{t`There is no page printer yet. Add one under Settings › Printers.`}</p>
      ) : (
        <>
          <div className="flex flex-col gap-3">
            <div className="grid gap-4 lg:grid-cols-3">
              <SelectField label={t`Printer`} value={printer.id} options={pagePrinters.map((p) => ({ id: p.id, label: p.name }))} onChange={choosePrinter} />
              {trays.length > 1 && tray ? (
                <SelectField label={t`Tray`} value={tray} options={trays.map((x) => ({ id: x.key, label: x.label }))} onChange={chooseTray} />
              ) : (
                <p className={`${HINT} self-end`}>{calibration.isPending || choosing ? t`Loading…` : trays[0] ? trays[0].label : t`This printer has no tray to calibrate.`}</p>
              )}
              {type ? <SheetTypeCombobox label={t`Sheet type`} types={usable} value={type.key} onChange={chooseType} /> : null}
            </div>
            <PrinterRow printer={printer} status={status.data} />
          </div>

          {calibration.isPending || choosing ? (
            <p role="status" className="text-ink-2">{t`Loading…`}</p>
          ) : calibration.isError ? (
            <p role="alert" className="text-bad">
              {calibration.error instanceof ApiError && calibration.error.code === "printer_not_allowed"
                ? t`This key may not use this printer.`
                : t`The calibration could not be loaded.`}
            </p>
          ) : tray ? (
            <Workbench
              key={`${printer.id}/${tray}`}
              printer={printer}
              tray={tray}
              tab={search.view}
              onTabChange={chooseTab}
              type={type}
              types={types}
              trayLabel={trays.find((x) => x.key === tray)?.label ?? tray}
              labelOf={(key) => trays.find((x) => x.key === key)?.label ?? key}
              lastSheetTray={status.data?.last_sheet_tray ?? null}
              lastCalibrationPrint={status.data?.last_calibration_print ?? null}
              stored={calibration.data.find((r) => r.tray === tray)}
            />
          ) : null}
        </>
      )}
    </div>
  );
}

interface WorkbenchProps {
  printer: Printer;
  tray: string;
  trayLabel: string;
  /** The label of any tray of this printer, for the warnings that name another one. */
  labelOf: (key: string) => string;
  /** The tray the newest sheet page used, from the printer status. */
  lastSheetTray: string | null;
  /** The tray and time of the newest calibration page. */
  lastCalibrationPrint: PrinterStatus["last_calibration_print"];
  stored: CalibrationRead | undefined;
  /** The open tab, from the address; undefined opens Result when a correction is stored, else Print page. */
  tab: CalibrationTab | undefined;
  onTabChange: (tab: CalibrationTab) => void;
  /** The sheet type of the page head; undefined while the types load or when none fits. */
  type: SheetTypeRead | undefined;
  types: ReturnType<typeof useSheetTypes>;
}

/** Everything for one printer and tray; it is rebuilt when either changes (the type lives in the address). */
function Workbench({ printer, tray, trayLabel, labelOf, lastSheetTray, lastCalibrationPrint, stored, tab, onTabChange, type, types }: WorkbenchProps) {
  const { t } = useLingui();
  const session = useSession();
  const canPrint = session.scope === "print" || session.scope === "admin";
  const admin = session.scope === "admin";

  // The values of step 2 live here: the form edits them and the readings helper fills them.
  const text = useNumberText();
  const key = stored?.updated_at ?? "none";
  // `fit` is what the values were fitted from (type version, print, readings); null for values typed by hand.
  const [draft, setDraft] = useState<{ key: string; fields: Draft; fit: Fit | null }>(() => ({ key, fields: draftOf(stored, text), fit: null }));
  // The stored values changed (a save, a reset, another tab): the form follows them.
  if (draft.key !== key) setDraft({ key, fields: draftOf(stored, text), fit: null });
  // A fit result is saved as measured on the type it was fitted on; typed values on the type chosen now.
  const measuredOn: MeasuredOn | null = draft.fit
    ? { type_key: draft.fit.type_key, version: draft.fit.version }
    : type
      ? { type_key: type.key, version: type.current_version }
      : null;
  // The type the stored correction was measured on, for the geometry suggestion's sentence.
  const storedOn = stored?.measured_on ?? null;
  const storedOnType = storedOn ? (types.data ?? []).find((x) => x.key === storedOn.type_key) : undefined;
  // The line next to Save names the type the values belong to (#220, design 7.7).
  const nameOfType = (key: string) => {
    const known = (types.data ?? []).find((x) => x.key === key);
    return known ? typeLabelWithKey(known) : key;
  };
  const origin: Origin | null = draft.fit
    ? { fitted: true, typeName: nameOfType(draft.fit.type_key), version: draft.fit.version, run: draft.fit.run?.run_no ?? null, otherType: draft.fit.type_key !== type?.key }
    : measuredOn
      ? { fitted: false, typeName: nameOfType(measuredOn.type_key), version: measuredOn.version }
      : null;
  const measuredOnLabel = storedOnType ? typeLabelWithKey(storedOnType) : (storedOn?.type_key ?? null);

  // Whether a correction is stored decides which print is the obvious next step: measuring, or checking what was measured.
  const hasStored = hasValues(stored);
  const calibrationPrint = usePrintCalibrationPage(printer.id);
  const scale = useCalibrationScale().data;
  const checkPrint = usePrintCalibrationPage(printer.id);
  const [asking, setAsking] = useState(false);
  // A press while the calibration page is still being queued says so, instead of asking a question that cannot be acted on.
  const [pressedWhileBusy, setPressedWhileBusy] = useState(false);
  // The 24-hour window of the calibration print is counted from when the page was opened; a print made since is "now" or later.
  const [openedAt] = useState(() => Date.now());
  const warnings = trayWarnings({
    saveTray: tray,
    requested: lastCalibrationPrint ?? null,
    storedAt: stored?.updated_at ?? null,
    sheets: lastSheetTray,
    now: openedAt,
  });
  // The check print asks first: the same sheet again (the next pass) or a new one (design 7.2).
  const [checking, setChecking] = useState(false);
  // The probe print on plain paper (#241), next to the calibration page: same printer, tray and type to start with.
  const [probing, setProbing] = useState(false);
  const send = (print: PrintMutation, corrected: boolean, sheet?: CheckSheetMode) => {
    // A press while the same print is still being queued is ignored (the button may stay enabled, see `lockWhilePending`).
    if (type && !print.isPending) setPressedWhileBusy(false);
    if (type && !print.isPending)
      print.mutate({ tray, request: { type: type.key, version: type.current_version, corrected, ...(sheet ? { check_sheet: sheet } : {}) } });
  };

  // Without a tab in the address the page opens on Result when a correction is stored, else on Print page. The choice
  // is made once, when this printer and tray open: a correction saved later (here or in another session) does not move
  // the page to another tab under the user's eyes.
  const [defaultTab] = useState<CalibrationTab>(() => (hasStored ? "result" : "print"));
  const active: CalibrationTab = tab ?? defaultTab;

  return (
    <>
    <Tabs selectedKey={active} onSelectionChange={(key) => onTabChange(CALIBRATION_TABS.find((x) => x === key) ?? "print")} className="flex min-w-0 flex-col gap-6">
      <TabList aria-label={t`Calibration`} className="flex gap-1 overflow-x-auto border-b border-line">
        <Tab id="print" className={TAB}>{t`Print page`}</Tab>
        <Tab id="readings" className={TAB}>{t`Readings`}</Tab>
        <Tab id="result" className={TAB}>{t`Result`}</Tab>
        <Tab id="history" className={TAB}>{t`History`}</Tab>
      </TabList>
      <TabPanel id="result" shouldForceMount className={PANEL_TAB}>
      <CurrentValues stored={stored}>
        <div className="flex flex-col gap-5">
        {type && (
          <PrintAction
            printerId={printer.id}
            type={type}
            print={checkPrint}
            onPress={() => setChecking(true)}
            disabled={!canPrint || !hasStored}
            noKey={!canPrint}
            label={t`Print the check page (with correction)`}
            subject={t`Check page`}
            statusLabel={t`Check page status`}
            inView={active === "result"}
            doneHint={t`The check page printed. Measure the crossings again: each one should be within 0.5 mm.`}
            hint={hasStored ? t`Every crossing should be within 0.5 mm of the cut.` : t`Measure and save values first, then check.`}
            primary={hasStored}
          />
        )}
        <StillOff />
        </div>
      </CurrentValues>
      </TabPanel>

      <TabPanel id="print" shouldForceMount className={PANEL_TAB}>
      <section aria-labelledby="cal-step1-h" className={`${PANEL} flex flex-col gap-4`}>
        <h2 id="cal-step1-h" className={SECTION_HEADING}>{hasStored ? t`Measure again` : t`Step 1: Print the calibration page`}</h2>
        <TrayLine kind="prints" label={trayLabel} />
        <p className={`${HINT} max-w-prose`}>
          {hasStored
            ? t`Only needed when the check is off by more than 0.5 mm. Print it onto a real sheet of labels (the sheet is used up); it is always printed without correction.`
            : t`Print it onto a real sheet of labels (the sheet is used up). The page is always printed without correction, so what you measure is the printer's own deviation.`}
        </p>
        {types.isPending ? (
          <p role="status" className="text-ink-2">{t`Loading…`}</p>
        ) : types.isSuccess && types.data.length === 0 ? (
          <NoTypesInstalled />
        ) : !type ? (
          <p className="text-ink-2">{t`There is no sheet type with at least two columns and two rows.`}</p>
        ) : (
          <>
            <CalibrationSchematic geometry={type.geometry} typeName={typeLabelWithKey(type)} />
            <GapCrossing colGap={Math.min(2, type.geometry.cols - 1)} rowGap={Math.min(6, type.geometry.rows - 1)} />
            <CalibrationPageNotes printerId={printer.id} tray={tray} type={{ key: type.key, version: type.current_version }} />
            <PrintAction
              printerId={printer.id}
              type={type}
              print={calibrationPrint}
              onPress={() => {
                if (calibrationPrint.isPending) setPressedWhileBusy(true);
                else if (hasStored) setAsking(true);
                else send(calibrationPrint, false);
              }}
              busyNote={pressedWhileBusy && calibrationPrint.isPending ? t`A print is already on its way.` : ""}
              disabled={!canPrint}
              label={t`Print the calibration page (without correction)`}
              subject={t`Calibration page`}
              statusLabel={t`Calibration page status`}
              inView={active === "print"}
              doneHint={t`The calibration page printed. Now measure the crossings.`}
              primary={!hasStored}
              noKey={!canPrint}
              // The confirmation dialog hands focus back to this button when it closes: it must still be enabled then.
              lockWhilePending={!hasStored}
            >
              <a
                href={calibrationPdfUrl(printer.id, tray, { type: type.key, version: type.current_version, corrected: false })}
                download
                className={SECONDARY_BUTTON}
              >
                {t`Download PDF`}
              </a>
              <Button onPress={() => setProbing(true)} className={SECONDARY_BUTTON}>
                {t`Probe print on plain paper`}
              </Button>
            </PrintAction>
          </>
        )}
      </section>

      </TabPanel>

      <TabPanel id="readings" shouldForceMount className={PANEL_TAB}>
      <section aria-labelledby="cal-step2-h" className="flex min-w-0 flex-col gap-5">
        <div className="flex flex-col gap-1">
          <h2 id="cal-step2-h" className={`${SECTION_HEADING} m-0`}>{t`Readings`}</h2>
          <p className="m-0 max-w-prose text-ink-2">
            {t`Enter how far the ink landed from each printed crossing. Use the direction buttons so the sign is never a guess.`}
          </p>
          <TrayLine kind="saves" label={trayLabel} />
        </div>
        <ReadingGuide type={type ? { geometry: type.geometry, label: typeLabelWithKey(type) } : undefined} scale={scale} />
        {type && (
          <ReadingsHelper
            key={type.key}
            printerId={printer.id}
            tray={tray}
            type={type}
            labelOf={labelOf}
            measuredOn={measuredOnLabel}
            admin={admin}
            onFitted={(values, fit) => setDraft({ key, fields: draftOfValues(values, text), fit })}
          />
        )}
      </section>
      <section aria-labelledby="cal-values-h" className={`${PANEL} flex flex-col gap-4`}>
        <h3 id="cal-values-h" className={`${SECTION_HEADING} m-0`}>{t`Or enter the values directly`}</h3>
        <ValuesForm
          printer={printer}
          tray={tray}
          trayLabel={trayLabel}
          warnings={{ requested: warnings.requested && labelOf(warnings.requested), sheets: warnings.sheets && labelOf(warnings.sheets) }}
          hasStored={hasValues(stored)}
          fields={draft.fields}
          onChange={(fields) => setDraft({ key, fields, fit: null })}
          measuredOn={measuredOn}
          origin={origin}
          fit={draft.fit}
          admin={admin}
        />
      </section>
      </TabPanel>

      <TabPanel id="history" className={PANEL_TAB}>
        <HistoryPanel
          printerId={printer.id}
          printerName={printer.name}
          tray={tray}
          trayLabel={trayLabel}
          labelOf={labelOf}
          types={types.data ?? []}
          admin={admin}
        />
        {type ? (
          <TypeLog
            key={`${type.key}-${printer.id}-${tray}`}
            typeKey={type.key}
            typeName={typeLabelWithKey(type)}
            admin={admin}
            fixed={{ printerId: printer.id, printerName: printer.name, tray, trayLabel }}
            heading={t`Log of ${typeLabelWithKey(type)} for this printer and tray`}
          />
        ) : null}
      </TabPanel>
    </Tabs>

      <ModalDialog title={t`Print without correction?`} isOpen={asking} onClose={() => setAsking(false)} alert dismissable>
        <p className="m-0 [overflow-wrap:anywhere]">
          {t`A correction is stored for this tray. The calibration page is printed without it on purpose, to measure again. The stored values stay in place until you save a new measurement. To check the stored correction, print the check page.`}
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button className={SECONDARY_BUTTON} onPress={() => setAsking(false)}>{t`Cancel`}</Button>
          <Button
            className={SECONDARY_BUTTON}
            onPress={() => {
              setAsking(false);
              setChecking(true);
            }}
          >
            {t`Print the check page`}
          </Button>
          <Button
            className={PRIMARY_BUTTON}
            onPress={() => {
              setAsking(false);
              send(calibrationPrint, false);
            }}
          >
            {t`Measure again anyway`}
          </Button>
        </div>
      </ModalDialog>
      {type && (
        <ProbePrintDialog
          type={{ key: type.key, version: type.current_version }}
          printerId={printer.id}
          tray={tray}
          isOpen={probing}
          onClose={() => setProbing(false)}
        />
      )}
      {type && (
        <CheckPrintDialog
          printerId={printer.id}
          tray={tray}
          type={{ key: type.key, version: type.current_version }}
          isOpen={checking}
          onClose={() => setChecking(false)}
          onPrint={(sheet) => {
            setChecking(false);
            send(checkPrint, true, sheet);
          }}
        />
      )}
    </>
  );
}

/** Which tray a step is about: the page prints from it, the values are saved for it (#344). */
function TrayLine({ kind, label }: { kind: "prints" | "saves"; label: string }) {
  const { t } = useLingui();
  return <p className={`${HINT} m-0`}>{kind === "prints" ? t`Prints from: ${label}` : t`Saves for: ${label}`}</p>;
}

function CurrentValues({ stored, children }: { stored: CalibrationRead | undefined; children?: ReactNode }) {
  const { t, i18n } = useLingui();
  const text = useNumberText();
  const names = useValueNames();
  const has = hasValues(stored);
  const changed = stored?.updated_at ? new Date(stored.updated_at) : null;
  const value = (f: Field) => {
    const n = stored?.[f] ?? IDENTITY[f];
    return f.startsWith("offset") ? `${text(n)} mm` : f === "rotation_deg" ? `${text(n)}°` : text(n);
  };
  return (
    <section aria-labelledby="cal-current-h" className={PANEL}>
      <h2 id="cal-current-h" className={SECTION_HEADING}>{t`Current values`}</h2>
      {has ? (
        <>
          <dl className="m-0 mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-small sm:grid-cols-[repeat(5,auto)] sm:gap-y-0">
            {FIELDS.map((f) => (
              <div key={f} className="contents sm:flex sm:flex-col">
                <dt className="text-ink-2">{names[f]}</dt>
                <dd className="m-0 font-bold tabular-nums">{value(f)}</dd>
              </div>
            ))}
          </dl>
          {changed && !Number.isNaN(changed.getTime()) && (
            <p className={`${HINT} mt-3`}>
              {t`Last changed`}{" "}
              <time dateTime={stored!.updated_at!}>{changed.toLocaleString(i18n.locale, { dateStyle: "medium", timeStyle: "short" })}</time>
            </p>
          )}
        </>
      ) : (
        <p className={`${HINT} mt-2`}>{t`No correction stored for this tray.`}</p>
      )}
      {/* The check is the next step once a correction is stored, so it sits with the values it checks. */}
      {children && <div className="mt-4">{children}</div>}
    </section>
  );
}

type PrintMutation = ReturnType<typeof usePrintCalibrationPage>;

interface PrintActionProps {
  printerId: string;
  type: SheetTypeRead;
  /** The mutation lives in the page, so a dialog there can start either print. */
  print: PrintMutation;
  onPress: () => void;
  disabled: boolean;
  label: string;
  /** What the print is ("Calibration page"), for the status line. */
  subject: string;
  /** The accessible name of the status line. */
  statusLabel: string;
  /** Said once the page is out of the printer: the next step. */
  doneHint: string;
  /** Said under the row, whatever the print answers. */
  hint?: string;
  /** Said when a press is ignored because the print is still being queued. Its region is always in the page, so it is announced. */
  busyNote?: string;
  primary?: boolean;
  noKey: boolean;
  /** Off where a dialog returns focus to the button after it was pressed: it must not be disabled by then. A press while pending is ignored either way. */
  lockWhilePending?: boolean;
  /** More controls for the row next to the print button. */
  children?: ReactNode;
  /** False while its tab is not open: the status line then leaves the announcement to the notification stack. */
  inView?: boolean;
}

function PrintAction({ printerId, type, print, onPress, disabled, label, subject, statusLabel, doneHint, hint, busyNote, primary, noKey, lockWhilePending = true, children, inView = true }: PrintActionProps) {
  const { t } = useLingui();
  const hintId = useId();
  const noteId = useId();
  const errorText = useCalibrationErrorText();
  // What the last print answered belongs to the sheet type it was for: another type starts with a clean line.
  const current = print.variables?.request.type === type.key;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      {/* The row holds only controls. Whatever a print answers goes below it, so the buttons never move. */}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          isDisabled={disabled || (lockWhilePending && print.isPending)}
          onPress={onPress}
          // A disabled button leaves the tab order: the hint says why, so the button points to it.
          aria-describedby={[hint && hintId, busyNote && noteId].filter(Boolean).join(" ") || undefined}
          className={primary ? PRIMARY_BUTTON : SECONDARY_BUTTON}
        >
          {label}
        </Button>
        {children}
      </div>
      {hint && <p id={hintId} className={`${HINT} m-0`}>{hint}</p>}
      {busyNote !== undefined && (
        <p id={noteId} role="status" className={`${HINT} m-0 empty:hidden`}>
          {busyNote}
        </p>
      )}
      {noKey && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
      {print.isError && current && (
        <p role="alert" className="m-0 text-bad">
          {errorText(print.error, t`The page could not be queued.`)}
        </p>
      )}
      <PrintResult
        key={print.data?.job_id ?? "none"}
        jobId={print.isSuccess && current ? print.data.job_id : null}
        printerId={printerId}
        subject={subject}
        label={statusLabel}
        doneHint={doneHint}
        inView={inView}
      />
    </div>
  );
}

/** Where the values in the form came from: a fit of readings (on some type, maybe not the chosen one) or the hand. */
type Origin =
  | { fitted: true; typeName: string; version: number; run: number | null; otherType: boolean }
  | { fitted: false; typeName: string; version: number };

interface ValuesFormProps {
  printer: Printer;
  tray: string;
  trayLabel: string;
  /** The labels of the other trays to warn about (see `trayWarnings`), or `null`. */
  warnings: { requested: string | null; sheets: string | null };
  hasStored: boolean;
  fields: Draft;
  onChange: (fields: Draft) => void;
  measuredOn: MeasuredOn | null;
  origin: Origin | null;
  /** The fit the values came from, if they did: its print and readings are saved with them. */
  fit: Fit | null;
  admin: boolean;
}

function ValuesForm({ printer, tray, trayLabel, warnings, hasStored, fields, onChange, measuredOn, origin, fit, admin }: ValuesFormProps) {
  const { t } = useLingui();
  const names = useValueNames();
  const errorText = useCalibrationErrorText();
  const save = useSaveCalibration(printer.id);
  const reset = useResetCalibration(printer.id);
  const [invalid, setInvalid] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState<"saved" | "reset" | null>(null);
  const setField = (f: Field, v: string) => {
    onChange({ ...fields, [f]: v });
    setInvalid(null);
    setMessage(null);
  };

  const submit = () => {
    const parsed = {} as Record<Field, number>;
    for (const f of FIELDS) {
      const n = parseNumber(fields[f]);
      if (n === null) {
        const name = names[f]!;
        setInvalid(t`${name} is not a number.`);
        return;
      }
      parsed[f] = n;
    }
    setInvalid(null);
    setMessage(null);
    save.mutate(
      {
        tray,
        values: {
          ...parsed,
          ...(measuredOn ? { measured_on: measuredOn } : {}),
          // Fitted values carry their readings and print: the hub fits them again and keeps both in the history.
          ...(fit ? { readings: fit.readings, ...(fit.run ? { run_id: fit.run.id } : {}) } : {}),
        },
      },
      { onSuccess: () => setMessage("saved") },
    );
  };
  const doReset = () => {
    setConfirming(false);
    setMessage(null);
    reset.mutate({ tray }, { onSuccess: () => setMessage("reset") });
  };

  const number = (f: Field, label: string, description: string) => (
    <TextInput label={label} value={fields[f]} onChange={(v) => setField(f, v)} inputMode="decimal" mono description={description} />
  );
  const printerName = printer.name;
  const originLine = useOriginLine(origin);
  const { requested: requestedLabel, sheets: sheetsLabel } = warnings;

  return (
    <div className="flex flex-col gap-4">
      <p className={`${HINT} max-w-prose`}>
        {t`Enter what the printer did wrong; the hub applies the opposite itself.`}
      </p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {number("offset_x_mm", t`Offset X (mm)`, t`+ = printed too far right`)}
        {number("offset_y_mm", t`Offset Y (mm)`, t`+ = printed too low`)}
        {number("scale_x", t`Scale X`, t`above 1 = printed too large`)}
        {number("scale_y", t`Scale Y`, t`above 1 = printed too large`)}
        {number("rotation_deg", t`Rotation (°)`, t`+ = rotated clockwise`)}
      </div>

      {invalid && <p role="alert" className="m-0 text-bad">{invalid}</p>}
      {save.isError && <p role="alert" className="m-0 text-bad">{errorText(save.error, t`The correction could not be saved.`)}</p>}
      {reset.isError && <p role="alert" className="m-0 text-bad">{errorText(reset.error, t`The correction could not be reset.`)}</p>}
      {message === "saved" && save.isSuccess && <p role="status" className="m-0 text-ok">{t`Saved. New prints use this correction.`}</p>}
      {message === "reset" && reset.isSuccess && <p role="status" className="m-0 text-ok">{t`Reset. This tray prints without correction.`}</p>}

      {(requestedLabel || sheetsLabel) && (
        <div className="flex flex-col gap-1 rounded-r2 border border-warn bg-sunken p-3 [overflow-wrap:anywhere]">
          <strong>{t`Check the tray:`}</strong>
          {requestedLabel && <p className="m-0">{t`The calibration page was printed from ${requestedLabel}, but you are saving for ${trayLabel}.`}</p>}
          {sheetsLabel && <p className="m-0">{t`Sheets last printed from ${sheetsLabel}; this correction applies to ${trayLabel} only.`}</p>}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Button isDisabled={!admin || save.isPending} onPress={submit} className={PRIMARY_BUTTON}>
          {t`Save for this printer and tray`}
        </Button>
        {admin && hasStored && !confirming && (
          <Button isDisabled={reset.isPending} onPress={() => setConfirming(true)} className={SECONDARY_BUTTON}>
            {t`Reset to no correction`}
          </Button>
        )}
      </div>
      {origin && originLine && (
        <p className={origin.fitted && origin.otherType ? "m-0 text-small font-bold text-warn" : `${HINT} m-0`}>{originLine}</p>
      )}
      {!admin && <p className={HINT}>{t`Saving needs an admin key, because it changes every print on this tray.`}</p>}
      {confirming && (
        <div role="group" aria-label={t`Confirm the reset`} className="flex flex-col gap-3 rounded-r2 border border-warn bg-sunken p-3">
          <p className="m-0">{t`Remove the correction of ${trayLabel} on ${printerName}? Prints on this tray are then not corrected.`}</p>
          <div className="flex flex-wrap gap-3">
            <Button onPress={doReset} className={PRIMARY_BUTTON}>{t`Yes, reset`}</Button>
            <Button onPress={() => setConfirming(false)} className={SECONDARY_BUTTON}>{t`Cancel`}</Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** The sentence under the values that says what they were measured on (#220, design 7.7). */
function useOriginLine(origin: Origin | null): string | null {
  const { t } = useLingui();
  if (!origin) return null;
  const { typeName, version } = origin;
  if (!origin.fitted) return t`Typed by hand, saved for ${typeName} v${version}.`;
  const run = origin.run;
  if (run === null) {
    return origin.otherType
      ? t`Values from the readings of ${typeName} v${version}, not the sheet type chosen above.`
      : t`Values from the readings of ${typeName} v${version}.`;
  }
  return origin.otherType
    ? t`Values from the readings of ${typeName} v${version}, print #${run}, not the sheet type chosen above.`
    : t`Values from the readings of ${typeName} v${version}, print #${run}.`;
}

function draftOfValues(values: Record<Field, number>, text: (n: number) => string): Draft {
  const d = {} as Draft;
  for (const f of FIELDS) d[f] = text(values[f]);
  return d;
}
