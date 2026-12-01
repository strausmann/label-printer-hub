// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { I18n } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import type { PrinterModel } from "./api";

type ModelFacts = Pick<PrinterModel, "model_id" | "family" | "max_tape_mm" | "untested">;

/**
 * The display name of a printer model (#413). The hub sends facts only; the name comes from one translated template per
 * family, so a new model needs no entry here or in the catalogues: it is added in its driver alone. A model nobody has
 * printed on carries the shared "not tested" suffix.
 */
export function modelLabel(facts: ModelFacts, i18n: I18n): string {
  const model = facts.model_id;
  const width = facts.max_tape_mm;
  const name = facts.family === "ql" ? i18n._(msg`Brother ${model} (roll up to ${width} mm)`) : i18n._(msg`Brother ${model} (tape up to ${width} mm)`);
  return facts.untested ? i18n._(msg`${name} — not tested`) : name;
}

/** The model a new printer of `backend` starts with: the first tested one, else the first one. */
export function defaultModel(models: readonly PrinterModel[], backend: string): string {
  const own = models.filter((m) => m.backend === backend);
  return (own.find((m) => !m.untested) ?? own[0])?.model_id ?? "";
}
