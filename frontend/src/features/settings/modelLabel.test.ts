// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { afterAll, describe, expect, it } from "vitest";
import { initI18n } from "../../i18n";
import { PRINTER_MODELS } from "../test-api";
import { modelLabel } from "./modelLabel";

const byId = (id: string) => PRINTER_MODELS.find((m) => m.model_id === id)!;

afterAll(() => initI18n("en"));

describe("modelLabel", () => {
  it("model label uses the family template in en and de", async () => {
    await initI18n("en");
    expect(modelLabel(byId("PT-P750W"), i18n)).toBe("Brother PT-P750W (the hub prints tape up to 24 mm)");
    expect(modelLabel(byId("QL-820NWB"), i18n)).toBe("Brother QL-820NWB (the hub prints rolls up to 62 mm)");
    await initI18n("de");
    expect(modelLabel(byId("PT-P750W"), i18n)).toBe("Brother PT-P750W (der Hub druckt Band bis 24 mm)");
    expect(modelLabel(byId("QL-820NWB"), i18n)).toBe("Brother QL-820NWB (der Hub druckt Rollen bis 62 mm)");
  });

  it("untested model carries the suffix", async () => {
    await initI18n("en");
    expect(modelLabel(byId("PT-P900W"), i18n)).toBe("Brother PT-P900W (the hub prints tape up to 24 mm) — not tested");
    expect(modelLabel(byId("PT-P750W"), i18n)).not.toContain("not tested");
    await initI18n("de");
    expect(modelLabel(byId("PT-E550W"), i18n)).toBe("Brother PT-E550W (der Hub druckt Band bis 24 mm) — nicht getestet");
  });
});
