// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { LayoutPicker } from "../layout/LayoutPicker";
import { layoutDefaultFor, layoutWidthOf, type LayoutChoice } from "../layout/ql";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { usePrinterAdmin, usePrinterModels, type AdminPrinter, type PrinterCreate } from "./api";
import { modelLabel } from "./modelLabel";
import { SelectField, SwitchField, TextInput } from "./controls";
import { ApiError } from "../../api/client";
import { SaveFeedback, useErrorText } from "./feedback";
import { snmpPayload, storedSnmp, supportsDiscovery, targetChanged, type SnmpProblem } from "./snmp";
import { IppPrinterFields, trayPayload, trayProblem, useIppDraft, useTrayProblemText, useUriProblemText } from "./IppPrinterFields";
import { docsUrl } from "../../shell/docsUrl";

const SLUG = /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/;

const connectionOf = (printer: AdminPrinter | null) => (printer?.connection ?? {}) as { host?: string; port?: number; snmp?: unknown };
/** The hub's refusal of a changed target without a community (R-296-5a). */
const isCommunityRequired = (error: unknown) => error instanceof ApiError && error.code === "snmp_community_required";
const numberIn = (obj: Record<string, unknown> | undefined, key: string, fallback: number) => {
  const v = obj?.[key];
  return typeof v === "number" ? v : fallback;
};

/**
 * Add a printer or change one (D6). The slug, model and backend name the printer and
 * the driver, so they can only be chosen when it is created.
 */
export function PrinterForm({
  printer,
  onDone,
}: {
  printer: AdminPrinter | null;
  /** Called when the form closes. What was saved applies at once; the hub needs no restart. */
  onDone: () => void;
}) {
  const { t, i18n } = useLingui();
  const errorText = useErrorText();
  const uriText = useUriProblemText();
  const trayText = useTrayProblemText();
  const admin = usePrinterAdmin();
  // The model choice comes from the drivers the hub has (#413); the form keeps no list of its own.
  const editing = printer !== null;
  // Only a new printer chooses its model; editing shows the stored one. An existing tape printer needs its model's facts:
  // the rolls of a QL printer (the stored layout default is for the model's own roll, #259: 62 or 102 mm) and whether the
  // model has a half cutter (some P-touch models have not).
  const modelsQuery = usePrinterModels(!editing || printer?.backend !== "ipp");
  const models = modelsQuery.data ?? [];
  // A failed list is the reason no model can be chosen: the field says so, and as an invalid field it keeps the form
  // from being sent, so "choose a model" never appears for it.
  const modelsError = modelsQuery.isError ? t`The printer models could not be loaded.` : null;
  const conn = connectionOf(printer);

  const [name, setName] = useState(printer?.name ?? "");
  const [slug, setSlug] = useState("");
  const [backend, setBackend] = useState(printer?.backend ?? "ptouch");
  // "" until the person picks one: the hub has no default model, a tape printer is saved with the one chosen.
  const [model, setModel] = useState(printer?.model ?? "");
  // Alphabetical by model name, numbers by value, so a model is quickly found. Not grouped.
  const byName = (a: string, b: string) => a.localeCompare(b, "en", { numeric: true, sensitivity: "base" });
  const modelOptions = models
    .filter((m) => m.backend === backend)
    .sort((a, b) => byName(a.model_id, b.model_id))
    .map((m) => ({ id: m.model_id, label: modelLabel(m, i18n) }));
  const [host, setHost] = useState(conn.host ?? "");
  const [port, setPort] = useState(String(conn.port ?? 9100));
  const [timeout, setTimeoutValue] = useState(String(numberIn(printer?.queue, "timeout_s", 30)));
  const [halfCut, setHalfCut] = useState(Boolean(printer?.cut_defaults?.half_cut));
  // The roll the layout default is for; unknown (no control shown) until the model's rolls are loaded.
  // Unknown (models not loaded yet) counts as supported: the switch is hidden only for a model that says it has none.
  const halfCutSupported = models.find((m) => m.model_id === model)?.half_cut_supported !== false;
  const layoutWidth = layoutWidthOf(models.find((m) => m.model_id === model)?.tape_widths_mm);
  const storedLayout = layoutDefaultFor(printer?.layout_defaults, layoutWidth ?? 0);
  // The default is only sent when it was touched: saving the form must not pin the tape default.
  const [layoutDraft, setLayoutDraft] = useState<LayoutChoice | null>(null);
  const layoutShown = layoutDraft ?? storedLayout;
  const stored = storedSnmp(conn);
  // The community is write-only: the field starts empty, whatever is stored (R-296-2).
  const [discover, setDiscover] = useState(stored.discover);
  const [community, setCommunity] = useState("");
  const ipp = useIppDraft(printer);
  const [formError, setFormError] = useState<string | null>(null);

  const isIpp = backend === "ipp";
  const isQl = backend === "brother_ql";
  const pending = admin.create.isPending || admin.update.isPending;
  const serverError = admin.create.error ?? admin.update.error;
  const showSnmp = supportsDiscovery(backend);
  // A stored community is kept only for the host and port it was stored for (R-296-5a): say so before the submit.
  const communityAgain = editing && stored.communitySet && targetChanged(conn, host, port);
  const communityEmpty = community.trim() === "";
  const communityMissing = communityEmpty && (communityAgain || isCommunityRequired(serverError));
  // The hub's 422 belongs to the address and community the form held when it was sent: once either changes, it is stale.
  const againText = t`The host or port changed. Enter the SNMP community again, or restore the old address.`;
  const clearStaleCommunityError = () => {
    // The form's own refusal says the same thing as the hub's 422; both go once the person edits what they were about.
    if (formError === againText) setFormError(null);
    if (!isCommunityRequired(serverError)) return;
    admin.create.reset();
    admin.update.reset();
  };
  const hintText = t`The address changed, so the stored community is not reused. Enter it again.`;

  function submitIpp() {
    const timeoutNumber = Number(timeout);
    if (!name.trim()) return setFormError(t`The name is required.`);
    if (ipp.problem !== null) return setFormError(uriText(ipp.problem) ?? t`Enter the printer's address.`);
    if (!Number.isInteger(timeoutNumber) || timeoutNumber < 1 || timeoutNumber > 600) return setFormError(t`The queue timeout must be between 1 and 600 seconds.`);
    if (!editing && !SLUG.test(slug)) return setFormError(t`The slug uses lowercase letters, digits and dashes, 3 to 64 characters.`);
    if (!ipp.verified) return setFormError(t`Read the printer once before saving, so the hub knows its trays.`);
    const trayIssue = trayProblem(ipp.trays);
    if (trayIssue) return setFormError(trayText(trayIssue));
    setFormError(null);
    const connection = { uri: ipp.uri.trim(), tls_verify: ipp.tlsVerify };
    const queue = { timeout_s: timeoutNumber };
    const trays = trayPayload(ipp.trays);
    if (printer) {
      admin.update.mutate({ slug: printer.slug, body: { name: name.trim(), connection, queue, enabled: ipp.enabled, trays } }, { onSuccess: () => onDone() });
    } else {
      admin.create.mutate({ name: name.trim(), slug, backend: "ipp", connection, queue, enabled: ipp.enabled, trays }, { onSuccess: () => onDone() });
    }
  }

  const snmpText = (problem: SnmpProblem) =>
    problem === "community_required" ? t`Enter the SNMP community, or turn status discovery off.` : t`The SNMP community has at most 64 characters.`;

  function submit() {
    if (isIpp) return submitIpp();
    const portNumber = Number(port);
    const timeoutNumber = Number(timeout);
    if (!name.trim() || !host.trim()) return setFormError(t`Name and host are required.`);
    if (!editing && !model) return setFormError(t`Choose the printer's model.`);
    if (!Number.isInteger(portNumber) || portNumber < 1 || portNumber > 65535) return setFormError(t`The port must be between 1 and 65535.`);
    if (!Number.isInteger(timeoutNumber) || timeoutNumber < 1 || timeoutNumber > 600) return setFormError(t`The queue timeout must be between 1 and 600 seconds.`);
    if (!editing && !SLUG.test(slug)) return setFormError(t`The slug uses lowercase letters, digits and dashes, 3 to 64 characters.`);
    const snmp = showSnmp ? snmpPayload(stored.communitySet, { discover, community }) : null;
    if (snmp && "problem" in snmp) return setFormError(snmpText(snmp.problem));
    if (communityAgain && communityEmpty) return setFormError(againText);
    setFormError(null);
    // Rebuilt, not spread from the stored connection: the stored `snmp` carries `community_set`, never the community.
    const connection = { host: host.trim(), port: portNumber, ...(snmp ? snmp : {}) } as PrinterCreate["connection"];
    const queue = { timeout_s: timeoutNumber };
    // A printer without a half cutter (every QL, some P-touch models) always cuts fully: it has no half cut to default, so the
    // form sends none (263-63).
    const cut_defaults = isQl || !halfCutSupported ? undefined : { half_cut: halfCut };
    // PUT replaces the whole map: the other widths stay as they are stored.
    const layout_defaults =
      isQl && layoutDraft && layoutWidth !== null
        ? { ...(printer?.layout_defaults ?? {}), [String(layoutWidth)]: layoutDraft.orientation === "across" ? layoutDraft : { orientation: layoutDraft.orientation } }
        : undefined;
    if (printer) {
      admin.update.mutate({ slug: printer.slug, body: { name: name.trim(), connection, queue, cut_defaults, layout_defaults } }, { onSuccess: () => onDone() });
    } else {
      admin.create.mutate({ name: name.trim(), slug, model, backend: backend as PrinterCreate["backend"], connection, queue, cut_defaults, layout_defaults, enabled: true }, { onSuccess: () => onDone() });
    }
  }

  const heading = editing ? t`Edit ${printer.name}` : t`Add a printer`;
  return (
    <form
      aria-label={heading}
      className={`${PANEL} flex flex-col gap-5`}
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <h3 className="text-section font-bold">{heading}</h3>
      <div className="grid items-start gap-5 sm:grid-cols-2">
      <TextInput label={t`Name`} value={name} onChange={setName} />
      {editing ? null : (
        <TextInput label={t`Slug`} value={slug} onChange={setSlug} mono description={t`The short name in addresses and in the API. It cannot be changed later.`} />
      )}
      </div>
      {editing ? (
        printer.model ? (
          <p className="text-ink-2">
            {t`Model`}: <span className="font-bold text-ink">{printer.model}</span>
          </p>
        ) : null
      ) : (
        <div className="grid gap-5 sm:grid-cols-[minmax(14rem,1fr)_minmax(0,2fr)]">
          <SelectField
            label={t`Driver`}
            value={backend}
            options={[
              { id: "ptouch", label: "P-touch (PT)" },
              { id: "brother_ql", label: "Brother QL" },
              { id: "ipp", label: t`Page printer (IPP)` },
            ]}
            onChange={(next) => {
              setBackend(next);
              setModel("");
            }}
          />
          {isIpp ? null : (
            <SelectField
              label={t`Model`}
              value={model}
              options={modelOptions}
              onChange={setModel}
              placeholder={t`Choose a model`}
              isInvalid={modelsError !== null}
              errorMessage={modelsError ?? undefined}
            />
          )}
          {!isIpp && !editing && models.find((m) => m.model_id === model)?.untested === true && <UntestedNote />}
        </div>
      )}
      {isIpp ? (
        <IppPrinterFields draft={ipp} printerId={printer?.id} />
      ) : (
        <div className="grid gap-5 sm:grid-cols-[1fr_10rem]">
          <TextInput
            label={t`Host`}
            value={host}
            onChange={(next) => {
              clearStaleCommunityError();
              setHost(next);
            }}
            mono
          />
          <TextInput
            label={t`Port`}
            value={port}
            onChange={(next) => {
              clearStaleCommunityError();
              setPort(next);
            }}
            mono
            inputMode="numeric"
          />
        </div>
      )}
      {showSnmp ? (
        <div className="flex flex-col gap-4">
          <SwitchField
            label={t`Status discovery`}
            isSelected={discover}
            onChange={setDiscover}
            description={t`Reads the printer's state and tape over SNMP. Printing works without it.`}
          />
          <TextInput
            label={t`SNMP community`}
            type="password"
            autoComplete="off"
            value={community}
            onChange={(next) => {
              clearStaleCommunityError();
              setCommunity(next);
            }}
            mono
            invalid={communityMissing}
            validationBehavior="aria"
            description={
              communityMissing ? (
                <span className="font-bold text-bad">{hintText}</span>
              ) : stored.communitySet
                  ? t`A community is stored. Leave the field empty to keep it.`
                  : t`Usually public.`
            }
          />
          {/* One announcement when the hint appears (the text only changes then, so typing repeats nothing); the submit has its own alert. */}
          <p aria-live="polite" className="sr-only">
            {communityMissing ? hintText : ""}
          </p>
        </div>
      ) : null}
      <div className="grid items-start gap-5 sm:grid-cols-2">
      <TextInput label={t`Queue timeout (seconds)`} value={timeout} onChange={setTimeoutValue} inputMode="numeric" />
      {/* A QL printer always cuts fully; the half cut is a P-touch feature, and not every P-touch has the half cutter. */}
      {isIpp || isQl || !halfCutSupported ? null : (
        <SwitchField
          label={t`Half cut by default`}
          isSelected={halfCut}
          onChange={setHalfCut}
          description={t`Cuts the tape but leaves the backing, so a strip of labels stays together. Applies to every print with several labels on this printer. The API can override it per print; the web interface cannot yet.`}
        />
      )}
      </div>
      {isQl && layoutWidth !== null ? (
        <fieldset className="flex flex-col gap-3">
          <legend className="font-bold">{t`Label layout on ${layoutWidth} mm tape`}</legend>
          <p className="text-small text-ink-2">{t`What a print uses when it names no layout. The print dialog starts from this and can still change it.`}</p>
          <LayoutPicker
            orientation={layoutShown.orientation}
            preset={layoutShown.preset}
            onOrientation={(orientation) => setLayoutDraft({ ...layoutShown, orientation })}
            onPreset={(preset) => setLayoutDraft({ ...layoutShown, preset })}
            widthMm={layoutWidth}
          />
        </fieldset>
      ) : null}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" isDisabled={pending || (isIpp && !ipp.verified)} className={PRIMARY_BUTTON}>
          {editing ? t`Save printer` : t`Create printer`}
        </Button>
        <Button onPress={() => onDone()} className={SECONDARY_BUTTON}>
          {t`Cancel`}
        </Button>
      </div>
      <SaveFeedback error={formError ?? (serverError ? errorText(serverError) : null)} saved={false} />
    </form>
  );
}

/** Why a model is marked "not tested" and where to report a first print (newcomer walkthrough of 1.8.0-rc.1). */
function UntestedNote() {
  const { t, i18n } = useLingui();
  return (
    <p className="m-0 text-small text-ink-2 [overflow-wrap:anywhere] sm:col-span-2">
      {t`Not tested: the hub drives this model like a tested one, but nobody has printed on it with the hub yet. Please report your first print, whether it works or not.`}{" "}
      <a
        href={`${docsUrl("install/printers", i18n.locale)}#${i18n.locale === "de" ? "als-nicht-getestet-markierte-modelle" : "models-marked-not-tested"}`}
        target="_blank"
        rel="noopener noreferrer"
        className="font-bold text-link underline underline-offset-2"
      >
        {t`Where to report it`}
        <span className="sr-only"> {t`(opens in a new tab)`}</span>
      </a>
    </p>
  );
}

