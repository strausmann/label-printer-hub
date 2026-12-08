// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg, plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import { useLingui as useMacroLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { FIELD } from "../../shell/SignIn";
import { tapeMmOfStatus, useDebounced, useLabelLayout } from "../layout/ql";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { tapeWidthOf } from "../printers/model";
import { contentTypesFor, defaultContentTypeFor, isSpoolLabel, spoolLabelOffered, useContentTypeLabel } from "../lookup/apps";
import { clampCopies, MAX_COPIES, useCart, type ContentType, type LookupApp } from "../lookup/cart";
import { ItemPreview } from "../lookup/ItemPreview";
import { PrinterPicker, usePrinterChoice } from "../lookup/PrinterPicker";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { byLabelOrder, distinctItems, swatchBackground, useItemList, type LookupHit } from "./listApi";

/** Typing settles for this long before the list asks again. */
export const FILTER_DEBOUNCE_MS = 300;

const HEADING = { snipeit: msg`All items`, grocy: msg`All items`, spoolman: msg`All spools` };
const FILTER_LABEL = { snipeit: msg`Filter the items`, grocy: msg`Filter the items`, spoolman: msg`Filter the spools` };
const FILTER_HINT = {
  snipeit: msg`Every word must match.`,
  grocy: msg`Every word must match.`,
  spoolman: msg`Every word must match: vendor, filament, material, location or lot. A number is a spool ID, 41-50 a range of IDs.`,
};

const CHECKBOX = "size-5 shrink-0 accent-accent";

/**
 * The integration's items, newest first, filtered as you type, with checkboxes to put several into the cart at
 * once (#242, #383). The selection survives a new filter, so "bambu", pick three, "elegoo", pick two, add all five.
 */
export function ItemList({ app }: { app: LookupApp }) {
  const { t } = useMacroLingui();
  const { _ } = useLingui();
  const id = useId();
  const cart = useCart();
  const [filter, setFilter] = useState("");
  const query = useDebounced(filter.trim(), FILTER_DEBOUNCE_MS);
  const list = useItemList(app, query);
  const [selected, setSelected] = useState<ReadonlyMap<string, string>>(new Map());
  const [added, setAdded] = useState<{ added: number; already: number } | null>(null);
  // The printer picked here, remembered like in the cart and the item view (#491): the preview, the layouts and the
  // labels added follow it, and the cart opens on the same one.
  const printers = usePrinters();
  const statuses = usePrinterStatuses((printers.data ?? []).filter((p) => p.enabled));
  const { usable, selected: printer, choose } = usePrinterChoice(printers.data, statuses);
  const pagePrinter = printer?.backend === "ipp";
  const status = usePrinterStatus(printer?.id ?? "", !!printer && !pagePrinter);
  const tapeMm = tapeMmOfStatus(printer ? status.data : null);
  // The printer answered and named no tape: the 12 mm of `tapeMmOfStatus` is a guess, and the preview says so.
  const tapeAssumed = !!printer && !pagePrinter && status.isSuccess && tapeWidthOf(status.data) === null;
  const layout = useLabelLayout(printer, tapeMm);
  // What the added labels carry, as the item view picks it for one item (#383); the cart can change each line. Until
  // the user picks one, it follows the printer and tape like the item view (the spool label on a QL with a DK width).
  const [chosen, setContentType] = useState<ContentType | null>(null);
  const medium = { backend: printer?.backend, tapeMm };
  const startType = defaultContentTypeFor(app, { hasSwatch: app === "spoolman", ...medium });
  // A pick the tape no longer carries (Tower after a change to 12 mm tape) falls back to the start layout, as in the item
  // view, so the field, the preview and the labels added to the cart agree (#493).
  const pickWasDropped = chosen !== null && !spoolLabelOffered(chosen, medium);
  const contentType = chosen !== null && !pickWasDropped ? chosen : startType;
  // The field holds what is typed (it may be empty for a moment); the labels get the clamped number.
  const [copiesText, setCopiesText] = useState("1");
  const copies = clampCopies(Number(copiesText) || 1);
  const contentLabel = useContentTypeLabel();
  const selectAll = useRef<HTMLInputElement>(null);

  const pages = list.data?.pages ?? [];
  const items = distinctItems(pages);
  const total = pages[0]?.total ?? 0;
  const truncated = pages.some((p) => p.truncated);
  const shownSelected = items.filter((item) => selected.has(item.id)).length;
  const allShown = items.length > 0 && shownSelected === items.length;

  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = shownSelected > 0 && !allShown;
  }, [shownSelected, allShown]);

  const toggle = (item: LookupHit, on: boolean) =>
    setSelected((current) => {
      const next = new Map(current);
      if (on) next.set(item.id, item.name);
      else next.delete(item.id);
      return next;
    });

  const toggleShown = (on: boolean) =>
    setSelected((current) => {
      const next = new Map(current);
      for (const item of items) {
        if (on) next.set(item.id, item.name);
        else next.delete(item.id);
      }
      return next;
    });

  const addSelected = () => {
    const inCart = new Set(cart.items.filter((i) => i.app === app).map((i) => i.id));
    const ids = [...selected.keys()].sort(byLabelOrder);
    const fresh = ids.filter((itemId) => !inCart.has(itemId));
    for (const itemId of fresh) {
      cart.add({ app, id: itemId, name: selected.get(itemId)!, content_type: contentType, copies });
    }
    setAdded({ added: fresh.length, already: ids.length - fresh.length });
    setSelected(new Map());
  };

  const count = selected.size;
  // The preview draws the first chosen spool (in label order), else the first one listed.
  const firstChosen = [...selected.keys()].sort(byLabelOrder)[0];
  const sample = firstChosen !== undefined ? { id: firstChosen, name: selected.get(firstChosen)! } : items[0];

  return (
    <section aria-labelledby={`${id}-h`} className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id={`${id}-h`} className={SECTION_HEADING}>{_(HEADING[app])}</h2>
        {list.data ? (
          <span className="text-small text-ink-2 tabular-nums">
            {query === "" ? t`${total} in all` : plural(total, { one: "# match", other: "# matches" })}
          </span>
        ) : null}
      </div>

      <div className="flex flex-col gap-2">
        <input
          type="search"
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setAdded(null);
          }}
          aria-label={_(FILTER_LABEL[app])}
          aria-describedby={`${id}-hint`}
          placeholder={_(FILTER_LABEL[app])}
          enterKeyHint="search"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className={`${FIELD} focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link`}
        />
        <p id={`${id}-hint`} className="text-small text-ink-2">{_(FILTER_HINT[app])}</p>
      </div>

      <PrinterPicker printers={usable} value={printer?.id ?? null} onChange={choose} loading={printers.isPending} statuses={statuses} />

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label className="flex min-h-11 items-center gap-3">
          <input
            ref={selectAll}
            type="checkbox"
            checked={allShown}
            disabled={items.length === 0}
            onChange={(event) => toggleShown(event.target.checked)}
            className={CHECKBOX}
          />
          <span>{t`Select all shown (${items.length})`}</span>
        </label>
        <span className="flex-1" />
        <label className="flex items-center gap-2 text-small">
          <span className="font-bold">{t`Layout`}</span>
          <select value={contentType} onChange={(event) => setContentType(event.target.value as ContentType)} className={`${FIELD} min-w-0 sm:min-w-56`}>
            {contentTypesFor(app, medium).map((c) => (
              <option key={c} value={c}>
                {contentLabel(c)}
              </option>
            ))}
          </select>
        </label>
        {pickWasDropped && <span role="status" className="text-small text-ink-2">{t`This tape does not carry that layout; the label uses ${contentLabel(contentType)} instead.`}</span>}
        <label className="flex items-center gap-2 text-small">
          <span className="font-bold">{t`Copies`}</span>
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={MAX_COPIES}
            value={copiesText}
            onChange={(event) => setCopiesText(event.target.value)}
            onBlur={() => setCopiesText(String(copies))}
            className={`${FIELD} code w-20`}
          />
        </label>
        {count > 0 ? (
          <Button onPress={() => setSelected(new Map())} className={SECONDARY_BUTTON}>
            {t`Clear selection`}
          </Button>
        ) : null}
        <Button onPress={addSelected} isDisabled={count === 0} className={PRIMARY_BUTTON}>
          {count === 0 ? t`Add to cart` : t`Add ${count} to the cart`}
        </Button>
      </div>

      <p role="status" className="min-h-5 text-small text-ink">
        {added !== null ? (
          <>
            {added.added > 0
              ? t`Added ${added.added} to the cart.`
              : t`Nothing new for the cart.`}{" "}
            {added.already > 0 ? plural(added.already, { one: "# was already in it.", other: "# were already in it." }) : null}{" "}
            <Link to="/cart" className="text-link underline underline-offset-2">
              {t`Open the cart`}
            </Link>
          </>
        ) : count > 0 ? (
          t`${count} selected`
        ) : null}
      </p>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start">
        <aside aria-labelledby={`${id}-preview`} className="flex flex-col gap-2 rounded-r3 border border-line p-3 lg:sticky lg:top-20 lg:order-2">
          <h3 id={`${id}-preview`} className="font-bold">{t`Preview`}</h3>
          {pagePrinter ? (
            <p className="text-small text-ink-2">{t`On a page printer the cart places these labels on a sheet and shows the cells there.`}</p>
          ) : sample ? (
            <>
              <ItemPreview
                item={{ app, id: sample.id, name: sample.name, content_type: contentType }}
                tapeMm={tapeMm}
                layout={isSpoolLabel(contentType) ? undefined : layout.options}
              />
              <p className="text-small text-ink-2">
                {printer
                  ? tapeAssumed
                    ? t`${printer.name} reports no tape: drawn for ${tapeMm} mm tape.`
                    : t`For ${printer.name}, ${tapeMm} mm tape.`
                  : t`No printer chosen yet: drawn for ${tapeMm} mm tape.`}
              </p>
            </>
          ) : (
            <p className="text-small text-ink-2">{t`Nothing to show yet.`}</p>
          )}
        </aside>
        <div className="flex min-w-0 flex-col gap-3 lg:order-1">
          {list.isPending ? <p className="text-ink-2">{t`Loading…`}</p> : null}
          {list.isError ? <p className="text-ink-2">{t`The list could not be loaded.`}</p> : null}
          {list.data && items.length === 0 ? (
            <p className="text-ink-2">{query === "" ? t`Nothing here yet.` : t`Nothing matches.`}</p>
          ) : null}

          {items.length > 0 ? (
            <ul aria-label={_(HEADING[app])} className={`m-0 flex list-none flex-col p-0 ${list.isPlaceholderData ? "opacity-60" : ""}`}>
              {items.map((item) => (
                <ItemRow key={item.id} app={app} item={item} checked={selected.has(item.id)} onToggle={(on) => toggle(item, on)} />
              ))}
            </ul>
          ) : null}

          {truncated ? <p className="text-small text-ink-2">{t`Only the newest items were searched. To open an older one, enter its ID in the lookup field above.`}</p> : null}
          {list.hasNextPage ? (
            <Button onPress={() => void list.fetchNextPage()} isDisabled={list.isFetchingNextPage} className={`${SECONDARY_BUTTON} self-start`}>
              {list.isFetchingNextPage ? t`Loading…` : t`Show more`}
            </Button>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function ItemRow({ app, item, checked, onToggle }: { app: LookupApp; item: LookupHit; checked: boolean; onToggle: (on: boolean) => void }) {
  const { t } = useMacroLingui();
  const swatch = swatchBackground(item.colors ?? []);
  const facts = [
    item.detail,
    item.remaining_g !== null && item.remaining_g !== undefined ? t`${item.remaining_g} g left` : null,
    item.location,
  ].filter((f): f is string => Boolean(f));

  return (
    <li className="flex items-center gap-3 border-t border-line py-2 first:border-t-0">
      <label className="flex min-h-11 min-w-11 items-center justify-center">
        <input type="checkbox" checked={checked} onChange={(event) => onToggle(event.target.checked)} aria-label={t`Select ${item.name} (#${item.id})`} className={CHECKBOX} />
      </label>
      <span
        aria-hidden="true"
        className={`size-6 shrink-0 rounded-full border border-line-strong ${swatch ? "" : "bg-sunken"}`}
        style={swatch ? { background: swatch } : undefined}
      />
      <code className="w-12 shrink-0 text-code tabular-nums" title={item.id}>
        #{item.id}
      </code>
      <span className="flex min-w-0 flex-col">
        <Link to="/lookup/$app/$id" params={{ app, id: item.id }} className="truncate font-bold text-ink hover:underline">
          {item.name}
        </Link>
        {facts.length > 0 ? <span className="truncate text-small text-ink-2">{facts.join(" · ")}</span> : null}
      </span>
    </li>
  );
}
