/**
 * 指標序列 → 繪圖列。數值一律由 `web/src/indicators` 計算（不用繪圖函式庫的內建公式）；
 * 暖機期的 NaN 轉成缺欄位（函式庫視為空值）。成交量以股計算、換算張顯示。
 */
import { catalog, compute, type IndicatorParams } from "../../indicators";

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
  /** 原單位的指標值（vol_ma 為股）；暖機期為 null。 */
  values: Record<string, number | null>;
  /** 收盤不低於開盤（量柱配色）。 */
  up: boolean;
}

const TITLES: Record<string, Record<string, string>> = {
  boll: { mid: "中軌: ", upper: "上軌: ", lower: "下軌: " },
  macd: { dif: "DIF: ", signal: "MACD: ", hist: "OSC: " },
  rsi: { value: "RSI: " },
  kd: { k: "K: ", d: "D: " },
  vol_ma: { ma_short: "均量短: ", ma_long: "均量長: " },
  sma: { value: "SMA: " },
  ema: { value: "EMA: " },
};

export function figuresOf(id: string): FigureSpec[] {
  const spec = catalog.indicators.find((s) => s.id === id);
  if (!spec) return [];
  const lines: FigureSpec[] = spec.outputs.map(({ name }) => ({
    key: name,
    title: TITLES[id]?.[name] ?? `${name}: `,
    type: name === "hist" ? "bar" : "line",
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
  const scale = id === "vol_ma" ? SHARES_PER_LOT : 1;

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
