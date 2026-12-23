/** 籌碼副圖：三大法人（柱）、融資融券（線）。數值由 `model/extras/chips` 算好，這裡只畫。 */
import { registerIndicator, type Chart, type Indicator, type IndicatorDrawParams } from "klinecharts";

import { daysToIso } from "../../../data";
import { chipsRows, chipsSource, type ChipsRow, type ChipsSource } from "../../model/extras/chips";
import type { ChipsKind, ChipsPane, ChipsSeries, CrosshairInfo } from "../../port";
import { asDaily } from "../../model/intraday";
import type { ChartHost, PaneEntry } from "../host";
import { PALETTES, withAlpha } from "../theme";
import { strokeLine, type Dot } from "./polyline";

/** 圖上的值：張，券資比為 %。沒有值就沒有欄位。 */
interface Point {
  value?: number;
}
/** 函式庫會深層複製 extendData，所以只放函式。 */
interface Extend {
  points: () => Point[];
  color: (value: number) => string;
}
type Instance = Indicator<Point, unknown, Extend>;

const PANE_HEIGHT = 100;
const LOT = 1000;
const nameOf = (kind: ChipsKind) => `ks_chips_${kind}`;
const paneOf = (kind: ChipsKind) => `pane_chips_${kind}`;
/** 融資融券各序列用色盤的第幾色。 */
const LINE_COLORS: Partial<Record<ChipsSeries, number>> = { margin_balance: 1, short_balance: 0, short_ratio: 2 };

function drawLine({ ctx, chart, indicator, xAxis, yAxis }: IndicatorDrawParams<Point, unknown, Extend>): boolean {
  const { from, to } = chart.getVisibleRange();
  const segments: Dot[][] = [[]];
  for (let i = Math.max(0, from - 1); i < Math.min(indicator.result.length, to + 1); i++) {
    const value = indicator.result[i]?.value;
    // 缺值處斷開
    if (value === undefined) segments.push([]);
    else segments.at(-1)?.push({ x: xAxis.convertToPixel(i), y: yAxis.convertToPixel(value) });
  }
  strokeLine(ctx, segments, indicator.extendData.color(0), 1.5);
  return true;
}

let registered = false;
function register(): void {
  if (registered) return;
  registered = true;
  const calc = (bars: unknown[], indicator: Instance) => {
    const points = indicator.extendData.points();
    return bars.map((_, i) => points[i] ?? {});
  };
  registerIndicator<Point, unknown, Extend>({
    name: nameOf("institutional"),
    figures: [
      {
        key: "value",
        type: "bar",
        baseValue: 0,
        styles: ({ data, indicator }) => {
          const color = (indicator as unknown as Instance).extendData.color(data.current?.value ?? 0);
          return { style: "fill", color, borderColor: color };
        },
      },
    ],
    calc,
  });
  registerIndicator<Point, unknown, Extend>({ name: nameOf("margin"), figures: [{ key: "value", type: "line" }], calc, draw: drawLine });
}

interface Pane {
  config: ChipsPane;
  source: ChipsSource;
  rows: ChipsRow[];
  revision: number;
}

export function createChipsLayer(chart: Chart, host: ChartHost) {
  register();
  const panes = new Map<ChipsKind, Pane>();

  const compute = (pane: Pane) =>
    (pane.rows = chipsRows(pane.source, pane.config.series, {
      bars: host.bars(),
      interval: asDaily(host.interval()),
      columns: host.columns(),
      asOf: host.replayDate(),
    }));

  const pointsOf = ({ config: { series, visible }, rows }: Pane): Point[] =>
    visible === false
      ? []
      : rows.map(({ values }) => {
          const value = values[series] ?? null;
          return value === null ? {} : { value: series === "short_ratio" ? value : value / LOT };
        });

  const colorOf = (pane: Pane) => (value: number) => {
    const { up, down, lines } = PALETTES[host.theme()];
    const line = LINE_COLORS[pane.config.series];
    // 台股慣例：買超紅、賣超綠
    return line === undefined ? withAlpha(value >= 0 ? up : down, "b3") : (lines[line] as string);
  };

  const create = (kind: ChipsKind, pane: Pane) => {
    const paneId = paneOf(kind);
    const extendData: Extend = { points: () => pointsOf(pane), color: colorOf(pane) };
    chart.createIndicator({ name: nameOf(kind), id: nameOf(kind), paneId, extendData }, false);
    chart.setPaneOptions({ id: paneId, height: PANE_HEIGHT });
    chart.overrideYAxis({
      paneId,
      // 沒有值可畫時不顯示函式庫預設的 0～10 刻度
      createTicks: ({ defaultTicks }) => (pointsOf(pane).some((p) => p.value !== undefined) ? defaultTicks : []),
    });
  };

  const redraw = (kind: ChipsKind, pane: Pane) =>
    chart.overrideIndicator({
      id: nameOf(kind),
      name: nameOf(kind),
      // 參數有變函式庫才會重算
      calcParams: [++pane.revision],
      precision: pane.config.series === "short_ratio" ? 2 : 0,
    });

  return {
    set(items: readonly ChipsPane[]): void {
      const wanted = new Set(items.map(({ kind }) => kind));
      for (const kind of panes.keys()) {
        if (wanted.has(kind)) continue;
        chart.removeIndicator({ id: nameOf(kind) });
        panes.delete(kind);
      }
      for (const config of items) {
        const existing = panes.get(config.kind);
        const source = existing && existing.config.data === config.data ? existing.source : chipsSource(config);
        const pane: Pane = existing ?? { config, source, rows: [], revision: 0 };
        Object.assign(pane, { config, source });
        compute(pane);
        if (!existing) {
          panes.set(config.kind, pane);
          create(config.kind, pane);
        }
        redraw(config.kind, pane);
      }
    },
    sync(): void {
      for (const [kind, pane] of panes) {
        compute(pane);
        redraw(kind, pane);
      }
    },
    /** K 棒由函式庫追加，會自己觸發重算；這裡只更新數值。 */
    advance: () => panes.forEach(compute),
    entries: (): PaneEntry[] => [...panes.keys()].map((chips) => ({ key: { kind: "chips", chips }, paneId: paneOf(chips) })),
    valuesAt(index: number): NonNullable<CrosshairInfo["chips"]> {
      return [...panes].flatMap(([kind, { config, rows }]) => {
        const row = rows[index];
        if (!row || config.visible === false) return [];
        const { values, missingDays, through } = row;
        return [{ kind, values, missingDays, ...(through !== undefined && { through: daysToIso(through) }) }];
      });
    },
  };
}
