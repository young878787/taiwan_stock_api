import { describe, expect, it } from "vitest";

import { createFormState, editParam, syncFormState, viewParamsForm } from "../../../src/indicators/form_state";

const values = (view: ReturnType<typeof viewParamsForm>) => view.fields.map((f) => f.value);
const errors = (view: ReturnType<typeof viewParamsForm>) =>
  view.fields.filter((f) => f.error !== null).map((f) => f.field.name);

describe("參數表單狀態", () => {
  it("初始畫面顯示目前參數，缺的用預設值", () => {
    const view = viewParamsForm(createFormState("boll", { n: 10 }), "boll", { n: 10 });
    expect(values(view)).toEqual(["10", "2", "close"]);
    expect(errors(view)).toEqual([]);
    expect(view.formError).toBeNull();
  });

  it("合法輸入回傳完整參數", () => {
    const edit = editParam(createFormState("sma", {}), "sma", {}, "n", "5");
    expect(edit.params).toEqual({ n: 5, source: "close" });
    const enumEdit = editParam(createFormState("sma", {}), "sma", {}, "source", "high");
    expect(enumEdit.params).toEqual({ n: 20, source: "high" });
  });

  it.each(["", "  ", "0", "501", "2.5", "abc"])("不合法輸入 %j 不送出並顯示欄位錯誤", (text) => {
    const edit = editParam(createFormState("sma", {}), "sma", {}, "n", text);
    expect(edit.params).toBeNull();
    const view = viewParamsForm(edit.state, "sma", {});
    expect(values(view)).toEqual([text, "close"]);
    expect(errors(view)).toEqual(["n"]);
  });

  it("違反 fast < slow 時顯示表單錯誤；改另一欄滿足條件後兩欄一起送出", () => {
    const first = editParam(createFormState("macd", {}), "macd", {}, "fast", "30");
    expect(first.params).toBeNull();
    expect(viewParamsForm(first.state, "macd", {}).formError).toMatch(/fast.*slow/);
    const second = editParam(first.state, "macd", {}, "slow", "40");
    expect(second.params).toEqual({ fast: 30, slow: 40, signal: 9, source: "close" });
  });

  it("父層採用送出的值時保留使用者打的文字", () => {
    const edit = editParam(createFormState("boll", {}), "boll", {}, "k", "3.0");
    const next = syncFormState(edit.state, "boll", edit.params ?? {});
    expect(values(viewParamsForm(next, "boll", edit.params ?? {}))).toEqual(["20", "3.0", "close"]);
  });

  it("父層改成別的值或換指標時丟掉草稿", () => {
    const edit = editParam(createFormState("sma", {}), "sma", {}, "n", "0");
    const reset = syncFormState(edit.state, "sma", { n: 60 });
    expect(values(viewParamsForm(reset, "sma", { n: 60 }))).toEqual(["60", "close"]);
    const switched = syncFormState(edit.state, "ema", {});
    expect(values(viewParamsForm(switched, "ema", {}))).toEqual(["20", "close"]);
  });

  it("送出後父層又改回舊值，畫面跟著舊值", () => {
    const edit = editParam(createFormState("sma", {}), "sma", {}, "n", "5");
    const accepted = syncFormState(edit.state, "sma", { n: 5 });
    const undone = syncFormState(accepted, "sma", {});
    expect(values(viewParamsForm(undone, "sma", {}))).toEqual(["20", "close"]);
  });

  it("參數沒變時回傳同一個狀態物件（避免重繪迴圈）", () => {
    const state = createFormState("sma", {});
    expect(syncFormState(state, "sma", {})).toBe(state);
  });

  it("傳入的參數本身違規時顯示錯誤而不是丟例外", () => {
    const view = viewParamsForm(createFormState("sma", { n: 9999 }), "sma", { n: 9999 });
    expect(errors(view)).toEqual(["n"]);
  });
});
