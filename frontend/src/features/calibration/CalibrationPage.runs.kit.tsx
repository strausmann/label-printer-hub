// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { components } from "../../api/schema.gen";
import { typeLabelWithKey } from "../sheets/typeLabel";
import { SHEET_TYPE } from "../test-api";
import { BASE, enterAll } from "./CalibrationPage.kit";

// The prints (runs) of a tray and the readings typed against them, shared by the guided-readings files
// (CalibrationPage.guided.test.tsx and CalibrationPage.fitline.test.tsx). The two files run side by side.

export type Run = components["schemas"]["CalibrationRunRead"];

export const run = (over: Partial<Run>): Run => ({
  id: "run-x",
  run_no: 1,
  kind: "calibration_page",
  type_key: "L4736REV",
  version: 1,
  created_at: "2026-11-21T14:20:00Z",
  requested_tray: "main",
  actual_media_source: null,
  media_source_reported: true,
  retry: false,
  submitted: true,
  job_id: "dddddddd-0000-4000-8000-000000000012",
  check_sheet_id: null,
  pass_no: null,
  ...over,
});

export const SHEET_ID = "eeeeeeee-0000-4000-8000-000000000001";
// Newest first, as the server lists them.
export const RUNS: Run[] = [
  run({ id: "run-14", run_no: 14, kind: "check_page", created_at: "2026-11-21T15:10:00Z", check_sheet_id: SHEET_ID, pass_no: 2 }),
  run({ id: "run-13", run_no: 13, kind: "check_page", created_at: "2026-11-21T14:50:00Z", check_sheet_id: SHEET_ID, pass_no: 1 }),
  // Another type's page is the newest run of the tray: it never belongs to these readings.
  run({ id: "run-other", run_no: 16, kind: "calibration_page", type_key: "OTHERTYPE", version: 3, created_at: "2026-11-21T15:40:00Z" }),
  run({ id: "run-12", run_no: 12, kind: "calibration_page", created_at: "2026-11-21T14:20:00Z" }),
  run({ id: "run-9", run_no: 9, kind: "calibration_page", created_at: "2026-11-20T09:00:00Z" }),
];
const OPEN_SHEET = {
  check_sheet_id: SHEET_ID,
  next_pass: 3,
  passes: [
    { pass_no: 1, run_id: "run-13", run_no: 13 },
    { pass_no: 2, run_id: "run-14", run_no: 14 },
  ],
  passes_total: 3,
  passes_used: 2,
  run_line_slots: 2,
  passes_without_run_line: [],
};
export const withRuns = (extra: Record<string, unknown> = {}) => ({
  [`GET ${BASE}/main/runs`]: RUNS,
  [`GET ${BASE}/main/check-sheets/open`]: OPEN_SHEET,
  ...extra,
});

export const across = (crossing: string) => `Across at ${crossing} (mm)`;
export const down = (crossing: string) => `Down at ${crossing} (mm)`;

/** The first three suggested crossings of L4736REV, with plain values. */
export async function fillThreePlain() {
  await enterAll([
    [across("S1 · Z1"), "0,2"],
    [down("S1 · Z1"), "0,1"],
    [across("S3 · Z1"), "0,4"],
    [down("S3 · Z1"), "0"],
    [across("S1 · Z11"), "0,6"],
    [down("S1 · Z11"), "0,3"],
  ]);
}

export const TYPE_NAME = typeLabelWithKey(SHEET_TYPE);
export const RUN_12_LINE = `Values from the readings of ${TYPE_NAME} v1, print #12.`;

export async function chooseRun(name: RegExp) {
  await userEvent.click(await screen.findByRole("button", { name: /Readings from print/ }));
  await userEvent.click(await screen.findByRole("option", { name }));
}

