/** 指標清單 → 主圖疊加與副圖。計算走 `model/indicator_rows`（即 web/src/indicators）。 */
import { registerIndicator, type Chart, type Indicator, type IndicatorFigure, type IndicatorFigureStyle } from "klinecharts";

import { catalog, validateParams, type IndicatorParams } from "../../indicators";
import { figuresOf, indicatorRows, type IndicatorRow, type RowBar } from "../model/indicator_rows";
import type { ChartError, ChartIndicator, CrosshairInfo, ThemeName } from "../port";
import { PALETTES, withAlpha } from "./theme";

interface Extend {
  id: string;
  params: IndicatorParams;
  /** 輸出欄名 → 顏色；每個輸出欄都要有值（函式庫以深層合併更新）。 */
  colors: Record<string, string>;
  theme: ThemeName;
  report: (error: unknown) => void;
}

type Instance = Indicator<IndicatorRow, unknown, Extend>;

const NAMES: Record<string, string> = { sma: "SMA", ema: "EMA", boll: "BOLL", macd: "MACD", rsi: "RSI", kd: "KD", vol_ma: "成交量" };
const PANE_HEIGHT = { sub: 100, volume: 80 } as const;
const nameOf = (id: string) => `ks_${id}`;

function figureStyle(key: string, type: "line" | "bar", indicator: Instance, row: IndicatorRow | undefined): IndicatorFigureStyle {
  const { colors, theme } = indicator.extendData;
  const palette = PALETTES[theme];
  if (type === "line") return { color: colors[key] ?? palette.drawing };
  // 量柱依漲跌、OSC 柱依正負上色
  const rising = key === "volume" ? (row?.up ?? true) : ((row?.values[key] ?? 0) >= 0);
  const color = withAlpha(rising ? palette.up : palette.down, "b3");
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
      shortName: NAMES[spec.id] ?? spec.name,
      series: spec.pane === "main" ? "price" : spec.pane === "volume" ? "volume" : "normal",
      precision: spec.pane === "volume" ? 0 : 2,
      figures,
      ...(spec.pane === "volume" && { minValue: 0 }),
      calc: (bars, indicator) => {
        const { id, params, report } = indicator.extendData;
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

interface Applied {
  klineId: string;
  id: string;
  params: IndicatorParams;
  colors: Record<string, string>;
  /** 參數、顏色、主題的指紋；沒變就不覆寫（函式庫每次覆寫都重算版面）。 */
  signature: string;
}

export function createIndicatorLayer(chart: Chart, theme: () => ThemeName, onError: (error: ChartError) => void) {
  registerIndicators();
  const applied = new Map<string, Applied>();
  let sequence = 0;
  let requested: readonly ChartIndicator[] = [];

  const report = (error: unknown) =>
    onError({ code: "indicator", message: error instanceof Error ? error.message : String(error), cause: error });

  const colorsOf = (id: string, style: Record<string, string> | undefined, order: number) => {
    const { lines } = PALETTES[theme()];
    const outputs = figuresOf(id).filter((f) => f.type === "line");
    return Object.fromEntries(outputs.map((f, i) => [f.key, style?.[f.key] ?? (lines[(order + i) % lines.length] as string)]));
  };

  const set = (indicators: readonly ChartIndicator[]): void => {
    requested = indicators;
    const seen = new Map<string, number>();
    const next: { key: string; id: string; params: IndicatorParams; colors: Record<string, string> }[] = [];
    indicators.forEach((config, order) => {
      if (config.visible === false) return;
      try {
        const params = validateParams(config.id, config.params);
        const occurrence = seen.get(config.id) ?? 0;
        seen.set(config.id, occurrence + 1);
        next.push({ key: `${config.id}#${occurrence}`, id: config.id, params, colors: colorsOf(config.id, config.style, order) });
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

    for (const { key, id, params, colors } of next) {
      const spec = catalog.indicators.find((s) => s.id === id);
      if (!spec) continue;
      const extendData: Extend = { id, params, colors, theme: theme(), report };
      const update = { name: nameOf(id), calcParams: Object.values(params), extendData };
      const signature = JSON.stringify([update.calcParams, params, colors, theme()]);
      const current = applied.get(key);
      if (current) {
        if (current.signature === signature) continue;
        chart.overrideIndicator({ ...update, id: current.klineId });
        applied.set(key, { klineId: current.klineId, id, params, colors, signature });
        continue;
      }
      const klineId = `${key}@${++sequence}`;
      const paneId = spec.pane === "main" ? "candle_pane" : `pane_${key}`;
      chart.createIndicator({ ...update, id: klineId, paneId }, spec.pane === "main");
      if (spec.pane !== "main") chart.setPaneOptions({ id: paneId, height: PANE_HEIGHT[spec.pane] });
      applied.set(key, { klineId, id, params, colors, signature });
    }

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
    /** 第 index 根上各指標的值。 */
    valuesAt(index: number): CrosshairInfo["indicators"] {
      return [...applied.values()].map(({ klineId, id, params }) => {
        const [instance] = chart.getIndicators({ id: klineId });
        const row = instance?.result[index] as IndicatorRow | undefined;
        return { id, params, values: { ...row?.values } };
      });
    },
  };
}
