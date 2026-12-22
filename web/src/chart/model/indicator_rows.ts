/**
 * 指標序列 → 繪圖列。數值一律由 `web/src/indicators` 計算（不用繪圖函式庫的內建公式）；
 * 暖機期的 NaN 轉成缺欄位（函式庫視為空值）。成交量以股計算、換算張顯示。
 */
import { catalog, compute, type IndicatorParams } from "../../indicators";
import { inShares, isBar } from "../../indicators/catalog";

const SHARES_PER_LOT = 1000;

export interface RowBar {
  open: number;
  high: number;
  low: number;
  close: number;
  /** 股。 */
  volume?: number | undefined;
}

export interface FigureSpec {
  key: string;
  title: string;
  type: "line" | "bar";
}

export interface IndicatorRow {
  /** 各圖形的顯示值；缺值不放欄位。 */
  [key: string]: unknown;
  /** 原單位的指標值（vol_ma、obv 為股）；暖機期為 null。 */
  values: Record<string, number | null>;
  /** 收盤不低於開盤（量柱配色）。 */
  up: boolean;
}

export function figuresOf(id: string): FigureSpec[] {
  const spec = catalog.indicators.find((s) => s.id === id);
  if (!spec) return [];
  const lines: FigureSpec[] = spec.outputs.map(({ name, label }) => ({
    key: name,
    title: `${label ?? name}: `,
    type: isBar(name) ? "bar" : "line",
  }));
  return id === "vol_ma" ? [{ key: "volume", title: "量(張): ", type: "bar" }, ...lines] : lines;
}

export function indicatorRows(id: string, params: IndicatorParams, bars: readonly RowBar[]): IndicatorRow[] {
  const column = (pick: (bar: RowBar) => number | undefined) => bars.map((bar) => pick(bar) ?? NaN);
  const outputs = compute(
    id,
    {
      open: column((b) => b.open),
      high: column((b) => b.high),
      low: column((b) => b.low),
      close: column((b) => b.close),
      volume_shares: column((b) => b.volume),
    },
    params,
  );
  const names = Object.keys(outputs);
  const spec = catalog.indicators.find((s) => s.id === id);
  const scale = spec && inShares(spec) ? SHARES_PER_LOT : 1;

  return bars.map((bar, i) => {
    const values: Record<string, number | null> = {};
    const row: IndicatorRow = { values, up: bar.close >= bar.open };
    for (const name of names) {
      const value = (outputs[name] as Float64Array)[i] as number;
      values[name] = Number.isNaN(value) ? null : value;
      if (!Number.isNaN(value)) row[name] = value / scale;
    }
    if (id === "vol_ma" && bar.volume !== undefined) row.volume = bar.volume / SHARES_PER_LOT;
    return row;
  });
}
