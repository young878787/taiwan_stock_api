/** 指標模組的公開型別與錯誤。定義來源為 `contracts/indicators.json`。 */

/** 欄式序列；依時間升冪，以「根」計。 */
export type Column = Float64Array | number[];

/** 欄式 K 棒；只需提供該指標用到的欄位。 */
export interface IndicatorBars {
  open?: Column;
  high?: Column;
  low?: Column;
  close?: Column;
  volume_shares?: Column;
}

export type IndicatorParams = Record<string, number | string>;

/** 鍵為目錄的輸出欄名；長度與輸入相同，暖機期為 NaN。 */
export type IndicatorOutputs = Record<string, Float64Array>;

export type ParamSpec =
  | { name: string; label?: string; type: "integer" | "number"; default: number; min: number; max: number }
  | { name: string; label?: string; type: "enum"; default: string; values: string[] };

export type ParamField =
  | Extract<ParamSpec, { type: "enum" }>
  | (Extract<ParamSpec, { type: "integer" | "number" }> & { step: number });

export interface IndicatorSpec {
  id: string;
  name: string;
  /** 圖例用的短名。 */
  short_name?: string;
  category?: "trend" | "momentum" | "volatility" | "volume";
  summary?: string;
  /** 搜尋用的別名。 */
  keywords?: string[];
  pane: "main" | "sub" | "volume";
  inputs: ("source" | keyof IndicatorBars)[];
  params: ParamSpec[];
  constraints?: string[];
  outputs: { name: string; label?: string }[];
  /** 輸出欄名 → 第一個非暖機索引的運算式。 */
  warmup: Record<string, string>;
  formula: string;
}

export interface IndicatorCatalog {
  schema_version: number;
  tolerance: { abs_or_rel: number; rule: string };
  conventions: string[];
  indicators: IndicatorSpec[];
}

/** 參數違規；`field` 是出錯的參數名（指標代號不存在時為 `indicatorId`）。 */
export class IndicatorParamError extends Error {
  override readonly name = "IndicatorParamError";

  constructor(
    readonly field: string,
    message: string,
  ) {
    super(message);
  }
}

/** 輸入缺欄、長度不一或含缺值／非有限值；`index` 為第一個壞值的位置。 */
export class IndicatorInputError extends Error {
  override readonly name = "IndicatorInputError";

  constructor(
    readonly column: string,
    readonly index: number | null,
    message: string,
  ) {
    super(message);
  }
}
