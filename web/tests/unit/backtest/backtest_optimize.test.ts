/** 最佳化表單與結果的邏輯：可搜尋的參數、範圍展開、送出的契約、422 對應、熱圖。 */
import { describe, expect, it } from "vitest";

import type { OptimizeResult, OptimizeSpec } from "../../../src/data";
import { initialValues, valuesFromSpec, withUniverse } from "../../../src/backtest/form/spec";
import { buildGrid, median, shade } from "../../../src/backtest/optimize/grid";
import { showParams, showValue } from "../../../src/backtest/optimize/labels";
import { cautions } from "../../../src/backtest/optimize/OptimizeResultView";
import {
  applyParams,
  candidates,
  combinations,
  expand,
  initialSearch,
  searchErrors,
  searchFromSpec,
  suggest,
  validateSearch,
  type Candidate,
  type SearchValues,
} from "../../../src/backtest/optimize/space";
import { CATALOG, contract, FULL_SPEC, PRESET } from "./backtest_support";

const VALUES = initialValues(CATALOG, PRESET);
const FULL = valuesFromSpec(FULL_SPEC, CATALOG);
const find = (path: string, values = FULL): Candidate => candidates(values, CATALOG).find((c) => c.path === path) as Candidate;
const axis = (path: string, from: string, to: string, step: string) => ({ path, from, to, step });
const search = (changes: Partial<SearchValues> = {}): SearchValues => ({
  ...initialSearch(),
  axes: [axis("entry.fast", "5", "15", "5"), axis("entry.slow", "20", "60", "20")],
  ...changes,
});
const RESULT = contract<OptimizeResult>("examples/api/optimize_result/valid_grid.json");

describe("可搜尋的參數", () => {
  it("列出策略用到的每個參數與持股上限，不含代碼", () => {
    expect(candidates(VALUES, CATALOG).map((c) => c.path)).toEqual(["entry.fast", "entry.slow", "portfolio.max_positions"]);
    const paths = candidates(FULL, CATALOG).map((c) => c.path);
    expect(paths).toEqual(expect.arrayContaining(["universe.n", "filters.0.days", "ranking.days", "ranking.order", "exits.1.pct"]));
  });

  it("每個參數的預設範圍都合法，而且有 2 個以上的值", () => {
    const portfolio = withUniverse(VALUES, "mcap_top", CATALOG, PRESET);
    for (const values of [VALUES, FULL, portfolio]) {
      for (const option of candidates(values, CATALOG)) {
        const found = expand(suggest(option), option.param);
        expect("values" in found && found.values.length, option.path).toBeGreaterThanOrEqual(2);
      }
    }
  });

  it("百分比以 % 輸入、以比率送出，不帶浮點誤差", () => {
    expect(expand(axis("exits.1.pct", "5", "15", "2.5"), find("exits.1.pct").param)).toEqual({ values: [0.05, 0.075, 0.1, 0.125, 0.15] });
  });

  it.each([
    [["", "10", "1"], "都要填數字"],
    [["5", "10", "0"], "大於 0"],
    [["10", "5", "1"], "不得大於終點"],
    [["1", "900", "1"], "最多 200 個"],
    [["5", "6", "0.5"], "整數"],
    [["-5", "5", "1"], "之間"],
  ])("範圍 %j 擋下", ([from = "", to = "", step = ""], text) => {
    expect((expand(axis("entry.fast", from, to, step), find("entry.fast", VALUES).param) as { error: string }).error).toContain(text);
  });
});

describe("送出", () => {
  it("組出契約內容；空白的回撤上限是 null", () => {
    const { spec, errors } = validateSearch(VALUES, search(), CATALOG);
    expect(errors).toEqual({});
    expect(spec).toMatchObject({
      schema_version: 1,
      space: [
        { path: "entry.fast", values: [5, 10, 15] },
        { path: "entry.slow", values: [20, 40, 60] },
      ],
      constraints: { min_trades: 30, max_drawdown: null },
      validation: { holdout_years: 2, walk_forward: true, train_years: 5, test_years: 1 },
    });
    expect(validateSearch(VALUES, search({ maxDrawdown: "40" }), CATALOG).spec?.constraints?.max_drawdown).toBe(0.4);
  });

  it("超過上限、沒有選參數、欄位錯誤都擋下", () => {
    expect(validateSearch(VALUES, search({ maxTrials: "8" }), CATALOG).errors.form).toContain("超過上限");
    expect(validateSearch(VALUES, search({ maxTrials: "8", method: "random" }), CATALOG).spec).not.toBeNull();
    expect(validateSearch(VALUES, search({ axes: [] }), CATALOG).errors.form).toContain("至少要搜尋一個參數");
    const { spec, errors } = validateSearch(VALUES, search({ holdoutYears: "11", maxDrawdown: "0" }), CATALOG);
    expect(spec).toBeNull();
    expect(Object.keys(errors)).toEqual(["search.holdoutYears", "search.maxDrawdown"]);
  });

  it("換了進場條件，舊的參數不再搜尋", () => {
    const options = candidates({ ...VALUES, entry: { block: "breakout", params: { entry_n: "20", exit_n: "10" } } }, CATALOG);
    expect(combinations(search(), options)).toBe(1);
  });

  it("422 對回參數與策略欄位", () => {
    const { spec } = validateSearch(VALUES, search(), CATALOG);
    const errors = searchErrors(
      [
        { loc: ["body", "space", 1, "values", 0], msg: "慢線太短" },
        { loc: ["body", "base", "period", "start"], msg: "太早" },
        { loc: ["body", "validation", "holdout_years"], msg: "不到 1 年" },
      ],
      spec as OptimizeSpec,
      VALUES,
      CATALOG,
    );
    expect(errors).toEqual({ "axis.entry.slow": "慢線太短", "period.start": "太早", form: "不到 1 年" });
  });

  it("歷史紀錄帶回同一份設定", () => {
    const values = search({ maxDrawdown: "35", method: "random", trainYears: "4" });
    const { spec } = validateSearch(VALUES, values, CATALOG);
    expect(searchFromSpec(spec as OptimizeSpec, candidates(VALUES, CATALOG))).toEqual(values);
  });
});

it("把一組參數填回策略，不改到原本的設定", () => {
  const before = structuredClone(FULL_SPEC);
  const spec = applyParams(FULL_SPEC, { "exits.1.pct": 0.05, "ranking.order": "low", "portfolio.max_positions": 20, "universe.n": 50 });
  expect(FULL_SPEC).toEqual(before);
  expect([spec.exits?.[1]?.params?.pct, spec.ranking?.params?.order, spec.portfolio?.max_positions, spec.universe.params?.n]).toEqual([0.05, "low", 20, 50]);
});

describe("結果", () => {
  const [x, y] = RESULT.axes as [OptimizeResult["axes"][number], OptimizeResult["axes"][number]];
  const trial = (fast: number, slow: number, objective: number | null) =>
    ({ ...(RESULT.trials[0] as OptimizeResult["trials"][number]), params: { "entry.fast": fast, "entry.slow": slow }, objective }) as OptimizeResult["trials"][number];

  it("熱圖：列是縱軸、欄是橫軸，附相鄰中位數；沒試過的是空格", () => {
    const grid = buildGrid([trial(5, 20, 1), trial(10, 20, 3), trial(10, 40, 5), trial(15, 40, null)], x, y);
    expect(grid.map((row) => row.map((cell) => cell.value))).toEqual([[1, 3, null], [null, 5, null], [null, null, null]]);
    expect(grid[1]?.[1]).toEqual({ value: 5, trials: 1, around: 2 });
    expect(buildGrid([trial(5, 20, 1), trial(5, 40, 2)], x, undefined)).toEqual([[{ value: 1.5, trials: 2, around: null }, { value: null, trials: 0, around: 1.5 }, { value: null, trials: 0, around: null }]]);
    expect(median([])).toBeNull();
  });

  it("顏色以最大絕對值分四級，0 與缺值不上色", () => {
    expect([1, 0.5, 0.1, -1, 0, null].map((v) => shade(v, 1))).toEqual([4, 2, 1, -4, 0, 0]);
  });

  it("參數值帶單位、選項顯示名稱", () => {
    expect(showValue(CATALOG, { ...x, unit: "percent" }, 0.075)).toBe("7.5%");
    expect(showValue(CATALOG, { ...x, unit: "檔" }, 1000)).toBe("1,000 檔");
    expect(showValue(CATALOG, x, "low")).toBe("由低到高");
    expect(showParams(CATALOG, RESULT.axes, { "entry.fast": 5, "entry.slow": 20 })).toBe(`${x.title} 5、${y.title} 20`);
  });

  it("列出不能直接相信的理由", () => {
    expect(cautions(RESULT).join()).toMatch(/輸給大盤.*折減後 Sharpe 沒有通過/s);
    expect(cautions({ ...RESULT, holdout_views: 3 }).join()).toContain("第 3 次查看");
    expect(cautions({ ...RESULT, best: null })).toHaveLength(1);
    const good = { ...RESULT, walk_forward: null, deflated_sharpe: null, best: { ...(RESULT.best as object), holdout_benchmark: 0.01 } } as OptimizeResult;
    expect(cautions(good)).toEqual([]);
  });
});
