// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Shared class strings for the feature pages (tokens only; focus ring comes from react-aria's data attribute). */
const FOCUS =
  "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

export const SECONDARY_BUTTON =
  `press inline-flex h-11 items-center justify-center rounded-r2 border border-line-strong bg-surface px-4 text-small font-bold text-ink transition-colors duration-150 hover:bg-sunken data-[disabled]:opacity-60 ${FOCUS}`;

export const PRIMARY_BUTTON =
  `press inline-flex h-11 items-center justify-center rounded-r2 bg-accent px-5 font-bold text-accent-ink transition-colors duration-150 hover:bg-amber-600 hover:text-white data-[disabled]:opacity-60 ${FOCUS}`;

/** The one content width of a section (settings, about, archive empty state); set on the container, never on a block inside it. */
export const SECTION_WIDTH = "w-full max-w-4xl";
export const PANEL = "rounded-r3 border border-line bg-surface p-4";
export const SECTION_HEADING = "text-section font-bold";
