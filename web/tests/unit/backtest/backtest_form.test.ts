import { describe, expect, it } from "vitest";

import { errorsFromServer, followPreset, initialValues, paramsForm, validate, withTemplate, type FormValues } from "../../../src/backtest/form";
import { TEMPLATES } from "./backtest_support";

const [ema, macd, rsi] = TEMPLATES as [(typeof TEMPLATES)[number], (typeof TEMPLATES)[number], (typeof TEMPLATES)[number]];
const base = (changes: Partial<FormValues> = {}): FormValues => ({
  ...initialValues(TEMPLATES, { symbol: "2330", start: "2024-01-02", end: "2024-12-31" }),
  ...changes,
});

describe("由 params_schema 產生欄位", () => {
  it("整數、數值、列舉與預設值", () => {
    expect(paramsForm(macd.params_schema).fields.map((f) => [f.name, f.kind, f.default])).toEqual([
      ["fast", "integer", "12"],
      ["slow", "integer", "26"],
      ["signal", "integer", "9"],
      ["rule", "enum", "dif_above_signal"],
    ]);
    expect(paramsForm(rsi.params_schema).fields[1]).toMatchObject({ kind: "number", exclusiveMin: 0, exclusiveMax: 100 });
    expect(paramsForm(ema.params_schema).constraints).toEqual([["fast", "<", "slow"]]);
  });

  it("切換模板時參數換成該模板的預設", () => {
    const values = withTemplate(base({ params: { fast: "3", slow: "9" } }), rsi);
    expect(values.template).toBe("rsi_band");
    expect(values.params).toEqual({ n: "14", buy_below: "30", sell_above: "70" });
    expect(values.symbol).toBe("2330");
  });
});

describe("跟著看盤頁帶入標的與期間", () => {
  const last = { symbol: "2330", start: "2024-01-02", end: "2024-12-31" };
  const next = { symbol: "2454", start: "2025-01-02", end: "2025-12-31" };
  it("沒改過的欄位跟著變，改過的留著", () => {
    expect(followPreset(base(), last, next)).toMatchObject(next);
    expect(followPreset(base({ symbol: "0050" }), last, next)).toMatchObject({ ...next, symbol: "0050" });
    expect(followPreset(base({ start: "2020-01-02" }), last, next)).toMatchObject({ ...next, start: "2020-01-02" });
  });
  it("新值還沒有或沒變時原樣傳回", () => {
    const values = base();
    expect(followPreset(values, last, { symbol: "2330", start: "", end: "" })).toBe(values);
  });
});

describe("validate", () => {
  it("合法輸入組出 StrategySpec（數字轉型、成本選項）", () => {
    const { spec, errors } = validate(base({ category: "etf", slippageBps: "5", capital: "500000" }), ema);
    expect(errors).toEqual({});
    expect(spec).toEqual({
      schema_version: 1,
      template: "ema_cross",
      params: { fast: 12, slow: 26 },
      symbol: "2330",
      start: "2024-01-02",
      end: "2024-12-31",
      cost: { category_override: "etf", slippage_bps: 5 },
      initial_capital_twd: 500000,
    });
    expect(validate(base(), ema).spec?.cost).toEqual({ category_override: null, slippage_bps: 0 });
  });

  it.each([
    [{ symbol: "tsmc" }, "symbol"],
    [{ start: "" }, "start"],
    [{ start: "2025-01-01" }, "end"],
    [{ slippageBps: "201" }, "slippageBps"],
    [{ slippageBps: "" }, "slippageBps"],
    [{ capital: "0" }, "capital"],
    [{ params: { fast: "0", slow: "26" } }, "params.fast"],
    [{ params: { fast: "2.5", slow: "26" } }, "params.fast"],
    [{ params: { fast: "", slow: "26" } }, "params.fast"],
    [{ params: { fast: "26", slow: "26" } }, "params.fast"],
  ])("%j → %s 有錯、不送出", (changes, field) => {
    const { spec, errors } = validate(base(changes), ema);
    expect(spec).toBeNull();
    expect(Object.keys(errors)).toEqual([field]);
    expect(errors[field]).toBeTruthy();
  });

  it("開區間上下限", () => {
    const values = withTemplate(base(), rsi);
    for (const buy of ["0", "100"]) {
      expect(validate({ ...values, params: { ...values.params, buy_below: buy } }, rsi).errors["params.buy_below"]).toBeTruthy();
    }
    expect(validate({ ...values, params: { ...values.params, buy_below: "0.5" } }, rsi).spec).not.toBeNull();
  });
});

it("伺服器 422 對應回欄位；對不上的放表單層", () => {
  const detail = [
    { loc: ["body", "params", "fast"], msg: "fast 須小於 slow" },
    { loc: ["body", "slow"], msg: "超出範圍" },
    { loc: ["body", "start"], msg: "早於成本表起日" },
    { loc: ["body"], msg: "其他問題" },
  ];
  expect(errorsFromServer(detail, ema)).toEqual({
    "params.fast": "fast 須小於 slow",
    "params.slow": "超出範圍",
    start: "早於成本表起日",
    form: "其他問題",
  });
});
