/** 指標清單 → 主圖疊加與副圖。計算走 `model/indicator_rows`（即 web/src/indicators）。 */
import { registerIndicator, type Chart, type Indicator, type IndicatorFigure, type IndicatorFigureStyle } from "klinecharts";

import { catalog, validateParams, type IndicatorParams } from "../../indicators";
import { inShares } from "../../indicators/catalog";
import { figuresOf, indicatorRows, type IndicatorRow, type RowBar } from "../model/indicator_rows";
import type { ChartError, ChartIndicator, CrosshairInfo, ThemeName } from "../port";
import { CANDLE, type PaneEntry } from "./host";
import { dashPattern } from "./overlays/common";
import { PALETTES, withAlpha } from "./theme";

type LineStyle = Required<NonNullable<ChartIndicator["line"]>[string]>;
/** 輸出欄名 → 值；每條線都要有值（函式庫以深層合併更新，缺了會留下舊的）。 */
interface Look {
  colors: Record<string, string>;
  lines: Record<string, LineStyle>;
}
const DEFAULT_LINE: LineStyle = { width: 1, dash: "solid" };

interface Extend extends Look {
  id: string;
  params: IndicatorParams;
  theme: ThemeName;
  report: (error: unknown) => void;
  calculated: () => void;
}

type Instance = Indicator<IndicatorRow, unknown, Extend>;

const PANE_HEIGHT = 100;
/** 成交量疊在主圖下緣，用自己的座標軸，最高的量柱佔主圖約五分之一。 */
const VOLUME_AXIS = "ks_volume";
const VOLUME_HEADROOM = 5;
const PRICE_GAP = { top: 0.12, bottom: 0.06 };
const PRICE_GAP_WITH_VOLUME = { top: 0.12, bottom: 0.24 };
const nameOf = (id: string) => `ks_${id}`;

function figureStyle(key: string, type: "line" | "bar", indicator: Instance, row: IndicatorRow | undefined): IndicatorFigureStyle {
  const { colors, lines, theme } = indicator.extendData;
  const palette = PALETTES[theme];
  if (type === "line") {
    const { width, dash } = lines[key] ?? DEFAULT_LINE;
    return { color: colors[key] ?? palette.drawing, size: width, style: dash === "solid" ? "solid" : "dashed", dashedValue: dashPattern(dash, width) };
  }
  // 量柱依漲跌、OSC 柱依正負上色
  const rising = key === "volume" ? (row?.up ?? true) : ((row?.values[key] ?? 0) >= 0);
  const color = withAlpha(rising ? palette.up : palette.down, key === "volume" ? "59" : "b3");
  return { style: "fill", color, borderColor: color };
}

let registered = false;
function registerIndicators(): void {
  if (registered) return;
  registered = true;
  for (const spec of catalog.indicators) {
    const figures: IndicatorFigure<IndicatorRow>[] = figuresOf(spec.id).map(({ key, title, type }) => ({
      key,
      title,
      type,
      ...(type === "bar" && { baseValue: 0 }),
      styles: ({ data, indicator }) => figureStyle(key, type, indicator as unknown as Instance, data.current ?? undefined),
    }));
    registerIndicator<IndicatorRow, unknown, Extend>({
      name: nameOf(spec.id),
      shortName: spec.short_name ?? spec.name,
      series: spec.pane === "main" ? "price" : spec.pane === "volume" ? "volume" : "normal",
      precision: inShares(spec) ? 0 : 2,
      figures,
      ...(spec.pane === "volume" && { minValue: 0 }),
      calc: (bars, indicator) => {
        const { id, params, report, calculated } = indicator.extendData;
        calculated();
        try {
          return indicatorRows(id, params, bars as unknown as RowBar[]);
        } catch (error) {
          report(error);
          return bars.map(() => ({ values: {}, up: true }));
        }
      },
    });
  }
}

interface Applied extends Look {
  klineId: string;
  /** 在呼叫端清單中的位置。 */
  index: number;
  id: string;
  params: IndicatorParams;
  /** 參數、線條樣式、主題的指紋；沒變就不覆寫（函式庫每次覆寫都重算版面）。 */
  signature: string;
}

/** onValues：指標重算完成（函式庫非同步計算，同一批只通知一次）。 */
export function createIndicatorLayer(
  chart: Chart,
  theme: () => ThemeName,
  onError: (error: ChartError) => void,
  onValues: () => void,
) {
  registerIndicators();
  const applied = new Map<string, Applied>();
  let sequence = 0;
  let requested: readonly ChartIndicator[] = [];

  const report = (error: unknown) =>
    onError({ code: "indicator", message: error instanceof Error ? error.message : String(error), cause: error });

  let notifying = false;
  const calculated = () => {
    if (notifying) return;
    notifying = true;
    setTimeout(() => {
      notifying = false;
      onValues();
    });
  };

  let reserved: boolean | null = null;
  /** 有成交量時主圖價格往上讓出空間。座標軸重建（切換對數）後要重設。 */
  const reserveVolume = (force = false): void => {
    const wanted = [...applied.values()].some(({ id }) => id === "vol_ma");
    if (wanted === reserved && !force) return;
    reserved = wanted;
    const [axis] = chart.getYAxes({ paneId: CANDLE });
    if (axis) chart.overrideYAxis({ paneId: CANDLE, id: axis.id, name: axis.name, gap: wanted ? PRICE_GAP_WITH_VOLUME : PRICE_GAP });
  };

  const lookOf = ({ id, style, line, colorIndex = -1 }: ChartIndicator, index: number): Look => {
    const palette = PALETTES[theme()].lines;
    const order = colorIndex < 0 ? index : colorIndex;
    const outputs = figuresOf(id).filter((f) => f.type === "line");
    return {
      colors: Object.fromEntries(outputs.map((f, i) => [f.key, style?.[f.key] ?? (palette[(order + i) % palette.length] as string)])),
      lines: Object.fromEntries(outputs.map((f) => [f.key, { ...DEFAULT_LINE, ...line?.[f.key] }])),
    };
  };

  const set = (indicators: readonly ChartIndicator[]): void => {
    requested = indicators;
    const seen = new Map<string, number>();
    const next: ({ key: string; index: number; id: string; params: IndicatorParams } & Look)[] = [];
    indicators.forEach((config, order) => {
      if (config.visible === false) return;
      try {
        const params = validateParams(config.id, config.params);
        const occurrence = seen.get(config.id) ?? 0;
        seen.set(config.id, occurrence + 1);
        next.push({ key: `${config.id}#${occurrence}`, index: order, id: config.id, params, ...lookOf(config, order) });
      } catch (error) {
        report(error);
      }
    });

    const keep = new Set(next.map((n) => n.key));
    for (const [key, { klineId }] of applied) {
      if (keep.has(key)) continue;
      chart.removeIndicator({ id: klineId });
      applied.delete(key);
    }

    for (const { key, index, id, params, colors, lines } of next) {
      const spec = catalog.indicators.find((s) => s.id === id);
      if (!spec) continue;
      const extendData: Extend = { id, params, colors, lines, theme: theme(), report, calculated };
      const update = { name: nameOf(id), calcParams: Object.values(params), extendData };
      const signature = JSON.stringify([update.calcParams, params, colors, lines, theme()]);
      const current = applied.get(key);
      if (current) {
        current.index = index;
        if (current.signature === signature) continue;
        chart.overrideIndicator({ ...update, id: current.klineId });
        applied.set(key, { klineId: current.klineId, index, id, params, colors, lines, signature });
        continue;
      }
      const klineId = `${key}@${++sequence}`;
      const paneId = spec.pane === "sub" ? `pane_${key}` : CANDLE;
      const yAxisId = spec.pane === "volume" ? VOLUME_AXIS : undefined;
      chart.createIndicator({ ...update, id: klineId, paneId, ...(yAxisId && { yAxisId }) }, spec.pane !== "sub");
      if (spec.pane === "sub") chart.setPaneOptions({ id: paneId, height: PANE_HEIGHT });
      if (yAxisId) {
        chart.overrideYAxis({
          paneId: CANDLE,
          id: yAxisId,
          needWidget: false,
          gap: { top: 0, bottom: 0 },
          createRange: ({ defaultRange: range }) => {
            const to = range.to * VOLUME_HEADROOM;
            return { ...range, to, range: to, realTo: to, realRange: to, displayTo: to, displayRange: to };
          },
        });
      }
      applied.set(key, { klineId, index, id, params, colors, lines, signature });
    }
    reserveVolume();

    // valuesAt 依呼叫端傳入的清單順序回報，不是建立順序
    for (const { key } of next) {
      const entry = applied.get(key);
      if (!entry) continue;
      applied.delete(key);
      applied.set(key, entry);
    }
  };

  return {
    set,
    /** 主題改變後重新取色。 */
    refresh: () => set(requested),
    reserveVolume: () => reserveVolume(true),
    /** 副圖（不含主圖與疊在主圖上的）。 */
    paneEntries: (): PaneEntry[] =>
      [...applied].flatMap(([key, { index }]) => {
        const paneId = `pane_${key}`;
        return chart.getSize(paneId) ? [{ key: { kind: "indicator", index }, paneId }] : [];
      }),
    /** 第 index 根上各指標的值。 */
    valuesAt(index: number): CrosshairInfo["indicators"] {
      return [...applied.values()].map(({ klineId, index: position, id, params, colors }) => {
        const [instance] = chart.getIndicators({ id: klineId });
        const row = instance?.result[index] as IndicatorRow | undefined;
        return { index: position, id, params, values: { ...row?.values }, colors };
      });
    },
  };
}
