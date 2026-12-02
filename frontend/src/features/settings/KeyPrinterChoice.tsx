// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Checkbox, CheckboxGroup, Label, Radio, RadioGroup, Text } from "react-aria-components";
import { useAdminPrinters } from "./api";
import { HINT, LABEL } from "./controls";
import type { Restriction } from "./keyPrinters";

const FOCUS = "outline-none data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const TRACK = "grid w-fit auto-cols-fr grid-flow-col gap-0.5 rounded-r2 bg-sunken p-0.5";
const SEGMENT =
  "press flex min-h-11 min-w-0 cursor-pointer items-center justify-center rounded-r1 border border-transparent px-3 text-center text-small font-bold text-ink-2 transition-colors duration-150 " +
  "data-[selected]:border-line-strong data-[selected]:bg-surface data-[selected]:text-ink data-[disabled]:cursor-not-allowed data-[disabled]:opacity-60 " +
  FOCUS;

/**
 * Which printers a key may print on (newcomer walkthrough of 1.8.0-rc.1, mockup N3): all printers, or only the ticked
 * ones. With the admin scope the choice is fixed on all printers, because an admin key acts on every printer.
 */
export function KeyPrinterChoice({ value, onChange, admin }: { value: Restriction; onChange: (next: Restriction) => void; admin: boolean }) {
  const { t } = useLingui();
  const printers = useAdminPrinters();
  const mode = admin ? "all" : value.mode;
  const empty = !admin && mode === "only" && value.ids.length === 0;
  return (
    <div className="flex flex-col gap-2">
      <RadioGroup
        value={mode}
        onChange={(next) => onChange({ mode: next === "only" ? "only" : "all", ids: value.ids })}
        isDisabled={admin}
        orientation="horizontal"
        className="flex flex-col gap-1.5"
      >
        <Label className={LABEL}>{t`Printers`}</Label>
        <div className={TRACK}>
          <Radio value="all" className={SEGMENT}>{t`All printers`}</Radio>
          <Radio value="only" className={SEGMENT}>{t`Only these printers`}</Radio>
        </div>
        {admin ? <Text slot="description" className={HINT}>{t`An admin key always acts on every printer.`}</Text> : null}
      </RadioGroup>
      {mode === "only" ? (
        <>
          <CheckboxGroup
            aria-label={t`Printers this key may print on`}
            value={value.ids}
            onChange={(ids) => onChange({ mode: "only", ids })}
            className="flex flex-col rounded-r2 bg-sunken px-3 py-1"
          >
            {(printers.data ?? []).map((printer) => (
              <Checkbox key={printer.id} value={printer.id} aria-label={printer.name} className={`group flex min-h-11 items-center justify-between gap-3 rounded-r1 ${FOCUS}`}>
                <span className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="flex size-5 shrink-0 items-center justify-center rounded-r1 border border-line-strong bg-surface group-data-[selected]:border-accent group-data-[selected]:bg-accent"
                  >
                    <svg viewBox="0 0 12 12" width="12" height="12" className="fill-none stroke-accent-ink stroke-2 opacity-0 group-data-[selected]:opacity-100">
                      <path d="M2.5 6.5 5 9l4.5-5.5" />
                    </svg>
                  </span>
                  <span>{printer.name}</span>
                </span>
                <span aria-hidden="true" className="text-small text-ink-3">
                  {printer.model ?? ""}
                </span>
              </Checkbox>
            ))}
          </CheckboxGroup>
          <p className={HINT}>{t`The key can print only on the printers you tick. Grocy's label key should be limited to the printer of its labels.`}</p>
          {empty ? <p className="text-small font-bold text-bad">{t`Tick at least one printer.`}</p> : null}
        </>
      ) : null}
    </div>
  );
}
