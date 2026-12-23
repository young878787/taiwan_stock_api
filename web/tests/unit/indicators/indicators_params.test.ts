import { describe, expect, it } from "vitest";

import {
  catalog,
  compute,
  defaultParams,
  describeParams,
  evaluateWarmup,
  IndicatorParamError,
  validateParams,
  warmup,
} from "../../../src/indicators";

describe("目錄與參數", () => {
  it("catalog 即 contracts/indicators.json 的 12 個指標", () => {
    expect(catalog.indicators.map((s) => s.id)).toEqual(["sma", "ema", "boll", "macd", "rsi", "kd", "vol_ma", "bias", "wr", "atr", "dmi", "obv"]);
  });

  it("defaultParams 取自目錄，且每次回傳新物件", () => {
    expect(defaultParams("macd")).toEqual({ fast: 12, slow: 26, signal: 9, source: "close" });
    expect(defaultParams("boll")).toEqual({ n: 20, k: 2, source: "close" });
    expect(defaultParams("sma")).not.toBe(defaultParams("sma"));
  });

  it("validateParams 以預設值補齊缺少的參數", () => {
    expect(validateParams("sma", { n: 5 })).toEqual({ n: 5, source: "close" });
    expect(validateParams("kd")).toEqual({ n: 9, k_smooth: 3, d_smooth: 3 });
  });

  it("邊界值含端點", () => {
    expect(() => validateParams("sma", { n: 1 })).not.toThrow();
    expect(() => validateParams("sma", { n: 500 })).not.toThrow();
    expect(() => validateParams("boll", { k: 0.1 })).not.toThrow();
  });

  it.each([
    ["sma", { n: 0 }, "n"],
    ["sma", { n: 501 }, "n"],
    ["sma", { n: 2.5 }, "n"],
    ["sma", { n: "20" }, "n"],
    ["sma", { n: Number.NaN }, "n"],
    ["sma", { n: null }, "n"],
    ["sma", { n: undefined }, "n"],
    ["sma", { source: "volume_shares" }, "source"],
    ["sma", { period: 5 }, "period"],
    ["sma", { toString: 1 }, "toString"],
    ["boll", { n: 1 }, "n"],
    ["boll", { k: 0.05 }, "k"],
    ["boll", { k: Number.POSITIVE_INFINITY }, "k"],
    ["macd", { fast: 26 }, "fast"],
    ["macd", { fast: 30, slow: 20 }, "fast"],
    ["kd", { k_smooth: 51 }, "k_smooth"],
    ["vol_ma", { long: 0 }, "long"],
    ["wr", { n: 201 }, "n"],
    ["atr", { smooth: "ema" }, "smooth"],
    ["dmi", { adx_smooth: 0 }, "adx_smooth"],
    ["obv", { n: 5 }, "n"],
    ["nope", {}, "indicatorId"],
  ])("%s %o 違規時帶欄位名 %s", (id, params, field) => {
    const run = () => validateParams(id, params);
    expect(run).toThrow(IndicatorParamError);
    expect(run).toThrow(expect.objectContaining({ field }));
  });

  it("compute 也驗證參數", () => {
    expect(() => compute("macd", { close: [1, 2] }, { fast: 9, slow: 9 })).toThrow(IndicatorParamError);
  });

  it("describeParams 產生欄位描述", () => {
    expect(describeParams("boll")).toEqual([
      { name: "n", label: "天數", type: "integer", default: 20, min: 2, max: 500, step: 1 },
      { name: "k", label: "標準差倍數", type: "number", default: 2, min: 0.1, max: 10, step: 0.1 },
      { name: "source", label: "價格", type: "enum", default: "close", values: ["open", "high", "low", "close"] },
    ]);
  });
});

describe("暖機運算式", () => {
  it.each([
    ["sma", { value: 19 }],
    ["ema", { value: 19 }],
    ["boll", { mid: 19, upper: 19, lower: 19 }],
    ["macd", { dif: 25, signal: 33, hist: 33 }],
    ["rsi", { value: 14 }],
    ["kd", { k: 8, d: 8 }],
    ["vol_ma", { ma_short: 4, ma_long: 19 }],
    ["bias", { value: 19 }],
    ["wr", { value: 13 }],
    ["atr", { value: 13 }],
    ["dmi", { plus_di: 14, minus_di: 14, adx: 27 }],
    ["obv", { value: 0 }],
  ])("%s 預設參數", (id, expected) => {
    expect(warmup(id)).toEqual(expected);
  });

  it("只認識整數、變數、加減", () => {
    expect(evaluateWarmup("slow+signal-2", { slow: 26, signal: 9 })).toBe(33);
    expect(evaluateWarmup("n", { n: 14 })).toBe(14);
  });

  it.each(["", "-1", "n-", "n*2", "n - 1", "n--1", "(n)", "m-1", "constructor", "__proto__", "n.toString()"])(
    "拒絕 %j",
    (expr) => {
      expect(() => evaluateWarmup(expr, { n: 5 })).toThrow(/暖機運算式/);
    },
  );
});
