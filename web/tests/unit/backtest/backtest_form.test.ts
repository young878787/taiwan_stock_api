import { describe, expect, it } from "vitest";

import {
  blocksOf,
  defaultBlock,
  errorsFromServer,
  followPreset,
  initialValues,
  MAX_EXITS,
  tooLate,
  usedBlocks,
  validate,
  valuesFromSpec,
  withUniverse,
  type FormValues,
} from "../../../src/backtest/form/spec";
import type { StrategySpec } from "../../../src/data";
import { CATALOG, contract, FULL_SPEC, PRESET } from "./backtest_support";

const base = (): FormValues => initialValues(CATALOG, PRESET);
const errorsOf = (values: FormValues) => validate(values, CATALOG).errors;
const pick = (kind: Parameters<typeof defaultBlock>[1], id: string, params: Record<string, string> = {}) => {
  const block = defaultBlock(CATALOG, kind, id);
  return { ...block, params: { ...block.params, ...params } };
};

describe("預設值", () => {
  it("帶入目前標的與期間；單檔 1 股、100 萬", () => {
    const { spec, errors } = validate(base(), CATALOG);
    expect(errors).toEqual({});
    expect(spec).toMatchObject({
      schema_version: 2,
      universe: { block: "symbols", params: { symbols: ["2330"] } },
      period: { start: PRESET.start, end: PRESET.end },
      entry: { block: "ema_cross", params: { fast: 12, slow: 26 } },
      exits: [{ block: "signal_off", params: {} }],
      portfolio: { max_positions: 1 },
      execution: { price: "next_open", lot: 1, slippage_bps: 0, price_limits: false },
      capital_twd: 1_000_000,
    });
  });

  it("目錄裡每個積木的預設參數都通過前端檢查", () => {
    for (const kind of ["universe", "entry", "ranking"] as const) {
      for (const block of blocksOf(CATALOG, kind)) expect(errorsOf({ ...base(), [kind]: defaultBlock(CATALOG, kind, block.id) }), block.id).toEqual({});
    }
    for (const block of blocksOf(CATALOG, "filter")) expect(errorsOf({ ...base(), filters: [defaultBlock(CATALOG, "filter", block.id)] }), block.id).toEqual({});
    const exits = blocksOf(CATALOG, "exit").map((b) => defaultBlock(CATALOG, "exit", b.id));
    expect(errorsOf({ ...base(), ranking: pick("ranking", "momentum"), exits })).toEqual({});
  });

  it("換成投組：整張、1,000 萬、2013 起；使用者改過的欄位不動", () => {
    const portfolio = withUniverse(base(), "mcap_top", CATALOG, PRESET);
    expect(portfolio).toMatchObject({ lot: "1000", capital: "10000000", maxPositions: "10", start: "2013-01-01", ranking: { block: "momentum" } });
    expect(withUniverse(portfolio, "symbols", CATALOG, PRESET)).toMatchObject({ lot: "1", capital: "1000000", maxPositions: "1", start: PRESET.start });
    const edited = withUniverse({ ...base(), capital: "500000", start: "2020-01-01" }, "all_common", CATALOG, PRESET);
    expect(edited).toMatchObject({ capital: "500000", start: "2020-01-01", lot: "1000" });
  });

  it("外面換標的時只更新沒改過的欄位", () => {
    const next = { ...PRESET, symbol: "2317" };
    expect(followPreset(base(), PRESET, next).universe.params.symbols).toBe("2317");
    const edited = { ...base(), universe: pick("universe", "symbols", { symbols: "2303" }) };
    expect(followPreset(edited, PRESET, next).universe.params.symbols).toBe("2303");
    expect(followPreset(base(), PRESET, { ...PRESET, start: "", end: "2026-12-25" })).toMatchObject({ start: PRESET.start, end: "2026-12-25" });
  });
});

describe("送出前檢查", () => {
  it("百分比參數以 % 輸入、以比率送出", () => {
    const values = { ...base(), exits: [pick("exit", "stop_loss", { pct: "7.5" })] };
    expect(defaultBlock(CATALOG, "exit", "stop_loss").params.pct).toBe("10");
    expect(validate(values, CATALOG).spec?.exits).toEqual([{ block: "stop_loss", params: { pct: 0.075 } }]);
    expect(errorsOf({ ...base(), exits: [pick("exit", "stop_loss", { pct: "95" })] })["exits.0.params.pct"]).toBe("不得大於 90%");
  });

  it("參數的範圍、整數與大小關係", () => {
    const entry = (params: Record<string, string>) => errorsOf({ ...base(), entry: pick("entry", "ema_cross", params) });
    expect(entry({ fast: "30" })).toEqual({ "entry.params.fast": "快線根數須小於慢線根數" });
    expect(entry({ fast: "" })).toEqual({ "entry.params.fast": "請輸入數字" });
    expect(entry({ fast: "0" })).toEqual({ "entry.params.fast": "不得小於 1" });
    expect(entry({ fast: "1.5" })).toEqual({ "entry.params.fast": "需為整數" });
  });

  it("代碼：多檔、去重、擋下不合格式的", () => {
    const symbols = (text: string) => validate({ ...base(), universe: pick("universe", "symbols", { symbols: text }) }, CATALOG);
    expect(symbols("2330, 2317、00679b 2330").spec?.universe.params?.symbols).toEqual(["2330", "2317", "00679B"]);
    expect(symbols("TSMC").errors["universe.params.symbols"]).toContain("TSMC");
    expect(symbols(" ").errors["universe.params.symbols"]).toBeDefined();
  });

  it("期間、資金、部位與成本", () => {
    expect(errorsOf({ ...base(), start: "2024-12-31", end: "2024-12-31" })).toEqual({ "period.end": "結束日必須晚於起始日" });
    const wrong = errorsOf({ ...base(), start: "", capital: "0", maxPositions: "1.5", slippageBps: "-1", discount: "0", minCommission: "x" });
    expect(Object.keys(wrong).sort()).toEqual([
      "capital_twd", "cost.commission_discount", "cost.min_commission_twd", "execution.slippage_bps", "period.start", "portfolio.max_positions",
    ]);
  });

  it("出場條件不可重複；跌出排名要有排名", () => {
    const twice = { ...base(), exits: [pick("exit", "max_hold"), pick("exit", "max_hold")] };
    expect(errorsOf(twice)).toEqual({ "exits.1.block": "同一種出場條件只能用一次" });
    expect(errorsOf({ ...base(), exits: [pick("exit", "rank_out")] })["exits.0.block"]).toContain("排名");
  });

  it("每一種出場都能同時用，送出的設定符合契約上限", () => {
    const all = blocksOf(CATALOG, "exit");
    const maxItems = contract<{ properties: { exits: { maxItems: number } } }>("strategy_spec.schema.json").properties.exits.maxItems;
    expect(MAX_EXITS).toBe(maxItems);
    expect(all.length).toBeLessThanOrEqual(MAX_EXITS);
    const used = { ...base(), ranking: pick("ranking", "momentum"), exits: all.map((b) => defaultBlock(CATALOG, "exit", b.id)) };
    expect(validate(used, CATALOG).spec?.exits).toHaveLength(all.length);
    const lock = { ...base(), exits: [pick("exit", "profit_lock", { pct: "30", trail: "12" })] };
    expect(validate(lock, CATALOG).spec?.exits).toEqual([{ block: "profit_lock", params: { pct: 0.3, trail: 0.12 } }]);
  });

  it("傍晚才公布的資料不能選當日盤後定價", () => {
    const late: FormValues = { ...base(), filters: [pick("filter", "inst_net_buy")], price: "same_close" };
    expect(tooLate(late, CATALOG, "same_close")).toEqual(["法人買超占成交量"]);
    expect(errorsOf(late)["execution.price"]).toContain("法人買超占成交量");
    expect(errorsOf({ ...late, price: "next_open" })).toEqual({});
    expect(errorsOf({ ...base(), price: "same_close" })).toEqual({});
  });
});

describe("設定 ↔ 表單", () => {
  it("來回一致；省略的參數補上預設值", () => {
    const spec = validate(valuesFromSpec(FULL_SPEC, CATALOG), CATALOG).spec as StrategySpec;
    expect(spec).toMatchObject(FULL_SPEC);
    expect(spec.ranking?.params).toEqual({ days: 60, order: "high" });
    expect(validate(valuesFromSpec(spec, CATALOG), CATALOG).spec).toEqual(spec);
  });

  it("只有必填欄位的設定也能帶入", () => {
    const minimal = contract<{ spec: StrategySpec }>("examples/api/backtest_job/valid_legacy.json").spec;
    const { spec, errors } = validate(valuesFromSpec(minimal, CATALOG), CATALOG);
    expect(errors).toEqual({});
    expect(spec).toMatchObject(minimal);
  });

  it("目錄裡沒有的積木換成預設", () => {
    const values = valuesFromSpec({ ...FULL_SPEC, entry: { block: "gone" } }, CATALOG);
    expect(usedBlocks(values, CATALOG).map(({ path }) => path)).toContain("entry");
  });
});

describe("伺服器的 422", () => {
  const values = { ...base(), filters: [pick("filter", "min_turnover")] };
  it("對回欄位；對不上的併到 form", () => {
    const detail = [
      { loc: ["body", "entry", "params", "fast"], msg: "快線根數必須小於慢線根數" },
      { loc: ["body", "filters", 0, "params", "days"], msg: "太大" },
      { loc: ["body", "period", "start"], msg: "太早" },
      { loc: ["body", "filters", 3, "block"], msg: "沒有這個積木" },
      { loc: ["body"], msg: "其他" },
    ];
    expect(errorsFromServer(detail, values, CATALOG)).toEqual({
      "entry.params.fast": "快線根數必須小於慢線根數",
      "filters.0.params.days": "太大",
      "period.start": "太早",
      form: "沒有這個積木；其他",
    });
  });

  it("最佳化的策略放在 base 底下", () => {
    const detail = [{ loc: ["body", "base", "execution", "price"], msg: "太早成交" }];
    expect(errorsFromServer(detail, values, CATALOG, "base")).toEqual({ "execution.price": "太早成交" });
  });
});
