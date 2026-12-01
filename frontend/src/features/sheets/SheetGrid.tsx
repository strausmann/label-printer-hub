// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useCallback, useLayoutEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import {
  CELL_STATES,
  cellLabel,
  cellRect,
  cellStateWord,
  gridLayout,
  type GeometryMm,
  type GridCell,
  type GridCellState,
  type GridMode,
  type Translate,
} from "./cellState";

/** What a phone is assumed to be until the container has been measured (and in jsdom). */
const FALLBACK_WIDTH_PX = 360;

/**
 * Width of the element in px, kept up to date. Tolerates a missing `ResizeObserver` (jsdom, very old
 * browsers) by staying at the fallback; tests inject the width instead.
 */
function useContainerWidth(ref: RefObject<HTMLElement | null>, injected?: number): number {
  const [measured, setMeasured] = useState(FALLBACK_WIDTH_PX);
  // Layout effect: the first paint already has the measured width (no 360 px flash on a wide screen).
  useLayoutEffect(() => {
    const el = ref.current;
    if (injected !== undefined || !el || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const width = Math.round(el.clientWidth);
      if (width > 0) setMeasured(width);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref, injected]);
  return injected ?? measured;
}

// The five fills below are tokens only (src/design/tokens.css), so both themes follow.
// Every state also carries a marker that is not a colour: hatch, clock, question mark, fill, cross, dashes.
const SHAPE_CLASS: Record<GridCellState, string> = {
  free: "fill-transparent stroke-line-strong",
  used: "fill-sunken stroke-ink-3",
  reserved: "stroke-accent", // fill: the hatch, set as an attribute
  unconfirmed: "fill-surface stroke-warn",
  new: "fill-accent stroke-accent-ink",
  skipped: "fill-sunken stroke-ink-3",
};
// Over a rendered page (`overlayPng`) the state must not hide the preview: outline and marker only, no fill.
const OVERLAY_CLASS: Record<GridCellState, string> = {
  free: "fill-transparent stroke-line-strong",
  used: "fill-transparent stroke-ink-3",
  reserved: "stroke-accent", // fill: the hatch, lines only
  unconfirmed: "fill-transparent stroke-warn",
  new: "fill-transparent stroke-accent",
  skipped: "fill-transparent stroke-ink-3",
};
const STROKE_W: Record<GridCellState, number> = { free: 0.35, used: 0.3, reserved: 0.4, unconfirmed: 0.8, new: 0.4, skipped: 0.3 };
const DASH: Partial<Record<GridCellState, string>> = { free: "1.4 1", skipped: "1.2 0.9" };

/**
 * `id`: the hatch of used cells (45 degrees, ink); `${id}-reserved`: the hatch of reserved cells
 * (the other way round, accent on a soft ground; over a rendered page the ground is left out).
 */
function StatePatterns({ id, overlay }: { id: string; overlay?: boolean }) {
  return (
    <defs>
      <pattern id={id} patternUnits="userSpaceOnUse" width="1.8" height="1.8" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="1.8" className="stroke-ink-3" strokeWidth="0.5" />
      </pattern>
      <pattern id={`${id}-reserved`} patternUnits="userSpaceOnUse" width="1.6" height="1.6" patternTransform="rotate(-45)">
        {!overlay && <rect width="1.6" height="1.6" className="fill-accent-soft" />}
        <line x1="0" y1="0" x2="0" y2="1.6" className="stroke-reserved-line" strokeWidth="0.55" />
      </pattern>
    </defs>
  );
}

interface BodyProps {
  state: GridCellState;
  x: number;
  y: number;
  w: number;
  h: number;
  round: boolean;
  radius: number;
  patternId: string;
  /** The cell number, an aid for choosing cells (not printed), when set. */
  number?: number;
  numberMm?: number;
  isId?: boolean;
  hwMargin?: boolean;
  hoverable?: boolean;
  /** Drawn over the page image: outlines and markers only. */
  overlay?: boolean;
  /** The cell carries its own content (#248): no hatch and no state glyph, the content says it. */
  bare?: boolean;
  /** The content draws the state glyph itself (text mode): leave out the clock and the question mark. */
  noGlyph?: boolean;
}

/** One cell, drawn in mm: the shape of its state plus the non-colour marker, number and flags. */
function CellBody({ state, x, y, w, h, round, radius, patternId, number, numberMm = 3.5, isId, hwMargin, hoverable, overlay, bare, noGlyph }: BodyProps) {
  const cx = x + w / 2;
  const cy = y + h / 2;
  const r = w / 2;
  const glyph = Math.min(5, Math.min(h, w) * 0.5);
  // Rectangles: number left, glyph right. Round cells: number centred, glyph lower right.
  const gx = round ? cx + r * 0.5 : x + w - glyph * 0.5 - 1.4;
  const gy = round ? cy + r * 0.5 : cy;
  const shapeProps = {
    "data-shape": "cell",
    className: [overlay ? OVERLAY_CLASS[state] : SHAPE_CLASS[state], hoverable ? "group-hover/cell:stroke-link" : ""].filter(Boolean).join(" "),
    fill: state === "reserved" ? `url(#${patternId}-reserved)` : undefined,
    strokeWidth: overlay && state === "new" ? 1 : STROKE_W[state],
    strokeDasharray: DASH[state],
    "data-marker": state === "free" ? "free" : state === "new" ? "filled" : undefined,
  };
  const shape = (extra: Record<string, unknown> = {}) =>
    round ? (
      <circle cx={cx} cy={cy} r={r} {...shapeProps} {...extra} />
    ) : (
      <rect x={x} y={y} width={w} height={h} rx={radius} {...shapeProps} {...extra} />
    );
  const inset = 1.5;
  return (
    <g data-state={state}>
      {shape()}
      {(state === "used" || isId) && !bare &&
        (round ? (
          <circle cx={cx} cy={cy} r={r} fill={`url(#${patternId})`} data-marker="hatch" pointerEvents="none" opacity={overlay ? 0.4 : 1} />
        ) : (
          <rect x={x} y={y} width={w} height={h} rx={radius} fill={`url(#${patternId})`} data-marker="hatch" pointerEvents="none" opacity={overlay ? 0.4 : 1} />
        ))}
      {state === "skipped" && (
        <line
          data-marker="cross"
          x1={round ? cx - r * 0.55 : x + inset}
          y1={round ? cy - r * 0.55 : y + inset}
          x2={round ? cx + r * 0.55 : x + w - inset}
          y2={round ? cy + r * 0.55 : y + h - inset}
          className="stroke-ink-3"
          strokeWidth="0.5"
          pointerEvents="none"
        />
      )}
      {state === "reserved" && !noGlyph && (
        <g data-marker="clock" transform={`translate(${gx} ${gy})`} fill="none" className="stroke-ink" strokeWidth="0.6" pointerEvents="none">
          <circle r={glyph / 2} />
          <polyline points={`0,${-glyph * 0.3} 0,0 ${glyph * 0.22},${glyph * 0.12}`} strokeLinecap="round" strokeLinejoin="round" />
        </g>
      )}
      {state === "unconfirmed" && !noGlyph && (
        <text
          data-marker="question"
          x={gx}
          y={gy}
          fontSize={glyph * 1.25}
          fontWeight="700"
          textAnchor="middle"
          dominantBaseline="central"
          className="fill-warn"
          pointerEvents="none"
        >
          ?
        </text>
      )}
      {number !== undefined && (
        <text
          x={round ? cx : x + 1.6}
          y={round ? cy - (isId ? r * 0.15 : 0) : cy}
          fontSize={numberMm}
          fontWeight={state === "new" ? 800 : 500}
          textAnchor={round ? "middle" : "start"}
          dominantBaseline="central"
          className={`select-none ${state === "new" && !overlay ? "fill-accent-ink" : "fill-cell-number"} ${overlay ? "stroke-surface" : state === "used" ? "stroke-sunken" : state === "reserved" ? "stroke-accent-soft" : "stroke-transparent"}`}
          strokeWidth={overlay || state === "used" || state === "reserved" ? 0.7 : 0}
          paintOrder="stroke"
          pointerEvents="none"
        >
          {number}
        </text>
      )}
      {isId && !bare && (
        <text
          data-marker="id"
          x={round ? cx : x + 1.6 + String(number ?? "").length * numberMm * 0.62 + 1.2}
          y={round ? cy + r * 0.45 : cy}
          fontSize={numberMm * 0.72}
          fontWeight="800"
          textAnchor={round ? "middle" : "start"}
          dominantBaseline="central"
          className={`select-none ${state === "new" && !overlay ? "fill-accent-ink" : "fill-ink"}`}
          pointerEvents="none"
        >
          ID
        </text>
      )}
      {hwMargin && (
        <circle
          data-marker="hw-margin"
          cx={round ? cx + r * 0.7 : x + w - 1.4}
          cy={round ? cy - r * 0.7 : y + 1.4}
          r="1"
          className="fill-warn stroke-surface"
          strokeWidth="0.3"
          pointerEvents="none"
        />
      )}
    </g>
  );
}

const defaultSelectable = (mode: GridMode) => (cell: GridCell) =>
  mode === "select" ? cell.state === "free" : mode === "skip" ? cell.state === "new" : false;

export interface SheetGridProps {
  geometry: GeometryMm;
  cells: GridCell[];
  mode: GridMode;
  onToggle?: (cell: number) => void;
  /** Called with a cell's number when it gets focus or a tap, in every mode: the page shows what the cell holds. */
  onInspect?: (cell: number) => void;
  /** `view` only: called when a cell is pressed (a tap, a click, Space or Enter), not on focus — it opens the cell. */
  onOpen?: (cell: number) => void;
  /** The cell whose panel is open: cells that open a panel say whether theirs is expanded. */
  openedCell?: number | null;
  /** Rendered sheet page (data URL), drawn under the cells over the whole page. */
  overlayPng?: string;
  zoom?: 1 | 2;
  /** Accessible name of the grid, e.g. the sheet code. */
  label: string;
  /** Which cells can be toggled. Default: free cells in `select`, planned `new` cells in `skip`. */
  selectable?: (cell: GridCell) => boolean;
  /** Test seam: skips measuring the container. */
  containerWidth?: number;
  /** Preprinted areas of the sheet's type (#246), drawn hatched over the page: nothing is printed there. */
  zones?: readonly { x_mm: number; y_mm: number; w_mm: number; h_mm: number }[];
  /**
   * What a cell shows as text in the `view` mode (#248): its icon and up to two lines. Drawn only from what the
   * sheet already holds, never from a render. Where the cell is too small for text, only the icon is drawn and the
   * lines stay in the cell's name.
   */
  content?: (cell: GridCell) => CellContent | null;
}

/** The text of one cell in the sheet view (#248). */
export interface CellContent {
  /** Decorative: the lines and the cell's name carry the meaning. */
  icon: ReactNode;
  /** `data-cell-icon`: which icon it is (an integration, "not-recorded", "hand", "sheet-code", "printing"). */
  iconKey: string;
  /** One or two lines; the first is a code when `code` is set. */
  lines: readonly string[];
  code?: boolean;
  /** Softer ink: a note about the cell (not recorded, marked by hand), not what is on it. */
  muted?: boolean;
}

/** Below this the cell shows its icon only (a phone); above it the icon and the lines (spec 8.1, M13). */
const TEXT_MIN_PX = { w: 96, h: 44 } as const;
/** Below this a cell has no room for an icon either and is drawn as before. */
const ICON_MIN_PX = 26;

/**
 * The cell's content. Inside the foreignObject one CSS pixel is one millimetre of the page; text set at a font size of
 * a few "millimetre pixels" and scaled up is spaced badly. So the box is laid out at screen pixels (`wPx` × `hPx`) and
 * scaled down by the grid's scale once: the text is set at its real size.
 */
function CellText({ x, y, w, h, scale, number, content, round }: { x: number; y: number; w: number; h: number; scale: number; number: number | undefined; content: CellContent; round: boolean }) {
  const wPx = w * scale;
  const hPx = h * scale;
  const text = !round && wPx >= TEXT_MIN_PX.w && hPx >= TEXT_MIN_PX.h;
  const iconPx = text ? 13 : Math.min(16, Math.max(11, Math.min(wPx, hPx) * 0.32));
  const icon = (
    <span data-cell-icon={content.iconKey} aria-hidden="true" className="inline-flex shrink-0 [&>svg]:size-full" style={{ width: iconPx, height: iconPx }}>
      {content.icon}
    </span>
  );
  const [first, second] = content.lines;
  return (
    <foreignObject x={x} y={y} width={w} height={h} pointerEvents="none">
      <div style={{ width: wPx, height: hPx, transform: `scale(${1 / scale})`, transformOrigin: "0 0" }}>
        {text ? (
          <div className="flex size-full min-w-0 flex-col overflow-hidden px-1.5 py-1 leading-tight">
            {number !== undefined ? <span className="text-[10px] text-cell-number tabular-nums">{number}</span> : null}
            <span className={`mt-0.5 flex min-w-0 items-center gap-1 text-[12px] ${content.muted ? "text-ink-2" : "text-ink"}`}>
              {icon}
              <span className={`min-w-0 truncate ${content.code ? "font-mono font-bold" : ""}`}>{first}</span>
            </span>
            {second ? <span className="mt-0.5 min-w-0 truncate text-[11px] text-ink-2">{second}</span> : null}
          </div>
        ) : (
          // Icon only, in the middle of the cell: the number stays where the grid draws it.
          <div className={`flex size-full items-center justify-center ${content.muted ? "text-ink-2" : "text-ink"}`}>{icon}</div>
        )}
      </div>
    </foreignObject>
  );
}

/**
 * The cells of a label sheet at the sheet's true aspect ratio, as an ARIA grid.
 * Arrow keys move, Home/End jump to the row ends, Space or Enter toggles in `select`/`skip`.
 * On phones, selecting opens a zoomed view in its own scroll container so every cell is at least
 * 44 × 44 px (spec 17.6); the page itself never scrolls sideways.
 */
export function SheetGrid({ geometry: g, cells, mode, onToggle, onInspect, overlayPng, zoom = 1, label, selectable, containerWidth, zones = [], content, onOpen, openedCell = null }: SheetGridProps) {
  const { i18n } = useLingui();
  const t = useCallback<Translate>((d) => i18n._(d), [i18n]);
  const wrapRef = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const width = useContainerWidth(wrapRef, containerWidth);
  const layout = gridLayout(g, width, mode, zoom);
  const patternId = `hatch-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const total = g.cols * g.rows;
  const [active, setActive] = useState(1);

  const byNumber = useMemo(() => new Map(cells.map((c) => [c.cell, c])), [cells]);
  const canToggle = selectable ?? defaultSelectable(mode);
  const interactive = mode !== "view";
  const round = g.shape === "round";
  const radius = g.corner_radius ?? 1; // unknown radius: a slight rounding, the label shows "unknown"
  // Numbers are 14 px at most, however large the cell grows (a 1 x 7 lever-arch sheet has 190 mm wide cells).
  const numberMm = Math.min(g.label_h * 0.45, g.label_w * 0.3, 14 / layout.scale);
  const showNumbers = numberMm * layout.scale >= 7;
  const ringMm = 3 / layout.scale;

  const focusCell = (n: number) => {
    setActive(n);
    svgRef.current?.querySelector<SVGElement>(`[data-cell="${n}"]`)?.focus();
  };

  const toggle = (data: GridCell) => {
    onInspect?.(data.cell);
    if (mode === "view") onOpen?.(data.cell);
    if (interactive && onToggle && canToggle(data)) onToggle(data.cell);
  };

  const onKeyDown = (event: KeyboardEvent, n: number, data: GridCell) => {
    const col = (n - 1) % g.cols;
    let next = n;
    switch (event.key) {
      case "ArrowRight":
        if (col < g.cols - 1) next = n + 1;
        break;
      case "ArrowLeft":
        if (col > 0) next = n - 1;
        break;
      case "ArrowDown":
        if (n + g.cols <= total) next = n + g.cols;
        break;
      case "ArrowUp":
        if (n - g.cols >= 1) next = n - g.cols;
        break;
      case "Home":
        next = n - col;
        break;
      case "End":
        next = n - col + g.cols - 1;
        break;
      case " ":
      case "Enter":
        event.preventDefault();
        toggle(data);
        return;
      default:
        return;
    }
    event.preventDefault();
    if (next !== n) focusCell(next);
  };

  const scrolls = layout.tap || zoom > 1;
  const rows = Array.from({ length: g.rows }, (_, row) => row);
  return (
    <div
      ref={wrapRef}
      data-scroll={scrolls ? "both" : undefined}
      className={`w-full min-w-0 overscroll-contain ${scrolls ? "max-h-[70dvh] overflow-auto rounded-r2 border border-line" : ""}`}
    >
      <svg
        ref={svgRef}
        role="grid"
        aria-label={label}
        aria-rowcount={g.rows}
        aria-colcount={g.cols}
        aria-readonly={!interactive || undefined}
        width={layout.width}
        height={layout.height}
        viewBox={`0 0 ${layout.pageW} ${layout.pageH}`}
        className={`block select-none ${interactive ? "touch-manipulation" : ""}`}
      >
        <StatePatterns id={patternId} overlay={!!overlayPng} />
        <rect width={layout.pageW} height={layout.pageH} className="fill-surface stroke-line-strong" strokeWidth={0.4} />
        {overlayPng && <image href={overlayPng} x="0" y="0" width={layout.pageW} height={layout.pageH} preserveAspectRatio="none" />}
        {zones.length > 0 ? (
          <g data-zones="" aria-hidden="true" pointerEvents="none">
            <pattern id={`${patternId}-zone`} patternUnits="userSpaceOnUse" width="2.2" height="2.2" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="2.2" className="stroke-ink-3" strokeWidth="0.45" />
            </pattern>
            {zones.map((z, i) => (
              <rect key={i} data-zone="kept" x={z.x_mm} y={z.y_mm} width={z.w_mm} height={z.h_mm} fill={`url(#${patternId}-zone)`} className="stroke-ink-3" strokeWidth={0.3} />
            ))}
          </g>
        ) : null}
        {rows.map((row) => (
          <g key={row} role="row" aria-rowindex={row + 1}>
            {Array.from({ length: g.cols }, (_, col) => {
              const n = row * g.cols + col + 1;
              const data = byNumber.get(n) ?? { cell: n, state: "free" as const };
              const rect = cellRect(g, n);
              const enabled = interactive && canToggle(data);
              const shown = mode === "view" && content ? content(data) : null;
              const wPx = rect.w * layout.scale;
              const hPx = rect.h * layout.scale;
              const fits = shown !== null && wPx >= ICON_MIN_PX && hPx >= ICON_MIN_PX;
              const textMode = fits && !round && wPx >= TEXT_MIN_PX.w && hPx >= TEXT_MIN_PX.h;
              // In the view, a cell with content opens its panel on a press: it looks pressable.
              const opens = shown !== null;
              return (
                <g
                  key={n}
                  role="gridcell"
                  data-cell={n}
                  aria-colindex={col + 1}
                  aria-label={cellLabel(data, t)}
                  aria-disabled={interactive && !enabled ? true : undefined}
                  // A press opens the cell's panel (#248). The panel is a section beside the grid, not a dialog; "dialog"
                  // is the nearest popup kind, and aria-expanded says whether this cell's panel is the open one.
                  aria-haspopup={opens ? "dialog" : undefined}
                  aria-expanded={opens ? openedCell === n : undefined}
                  tabIndex={n === Math.min(active, total) ? 0 : -1}
                  onFocus={() => {
                    setActive(n);
                    onInspect?.(n);
                  }}
                  onKeyDown={(e) => onKeyDown(e, n, data)}
                  onClick={() => toggle(data)}
                  className={enabled || opens ? "group/cell outline-none cursor-pointer" : "group/cell outline-none"}
                >
                  {/* One accessible name: the aria-label. A <title> child would be announced as a second description. */}
                  <g className={enabled ? "press [transform-box:fill-box] origin-center" : undefined}>
                    <CellBody
                      state={data.state}
                      x={rect.x}
                      y={rect.y}
                      w={rect.w}
                      h={rect.h}
                      round={round}
                      radius={radius}
                      patternId={patternId}
                      number={showNumbers && !textMode ? n : undefined}
                      numberMm={numberMm}
                      isId={data.isId}
                      hwMargin={data.hwMargin}
                      hoverable={enabled || opens}
                      overlay={!!overlayPng}
                      bare={fits}
                      noGlyph={textMode}
                    />
                  </g>
                  {fits && shown ? (
                    <CellText x={rect.x} y={rect.y} w={rect.w} h={rect.h} scale={layout.scale} number={showNumbers ? n : undefined} content={shown} round={round} />
                  ) : null}
                  {round ? (
                    <circle cx={rect.x + rect.w / 2} cy={rect.y + rect.h / 2} r={rect.w / 2 + ringMm} fill="none" strokeWidth={ringMm}
                      data-ring="1" className="stroke-transparent group-focus-visible/cell:stroke-link" pointerEvents="none" />
                  ) : (
                    <rect x={rect.x - ringMm / 2} y={rect.y - ringMm / 2} width={rect.w + ringMm} height={rect.h + ringMm}
                      rx={radius + ringMm / 2} fill="none" strokeWidth={ringMm}
                      data-ring="1" className="stroke-transparent group-focus-visible/cell:stroke-link" pointerEvents="none" />
                  )}
                  {/* The touch target is the pitch box: the label plus half the gap on each side. */}
                  <rect
                    data-hit="1"
                    x={rect.x + rect.w / 2 - g.pitch_x / 2}
                    y={rect.y + rect.h / 2 - g.pitch_y / 2}
                    width={g.pitch_x}
                    height={g.pitch_y}
                    className="fill-transparent"
                  />
                </g>
              );
            })}
          </g>
        ))}
      </svg>
    </div>
  );
}

/** The six states with their markers and, when given, how many cells are in each. */
export function SheetLegend({ counts }: { counts?: Partial<Record<GridCellState, number>> }) {
  const { i18n, t: tm } = useLingui();
  const patternId = `hatch-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const t: Translate = (d) => i18n._(d);
  return (
    <div className="flex flex-col gap-2">
      <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-2 p-0 text-small">
        {CELL_STATES.map((state) => (
          <li key={state} className="flex items-center gap-2">
            <svg width="28" height="18" viewBox="0 0 14 9" aria-hidden="true" className="block shrink-0">
              <StatePatterns id={`${patternId}-${state}`} />
              <CellBody state={state} x={0.5} y={0.5} w={13} h={8} round={false} radius={1.2} patternId={`${patternId}-${state}`} />
            </svg>
            <span>{cellStateWord(state, t)}</span>
            {counts?.[state] !== undefined && <span className="font-bold tabular-nums">{counts[state]}</span>}
          </li>
        ))}
      </ul>
      <p className="m-0 text-small text-cell-number">{tm`1 = cell number (not printed)`}</p>
    </div>
  );
}
