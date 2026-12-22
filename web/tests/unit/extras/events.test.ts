/** 除權息標記的位置與文字（計畫書 §1.4、V5）。 */
import { describe, expect, it } from "vitest";

import { crowded, eventName, placeEvents } from "../../../src/chart/model/extras/events";
import type { ChartBar } from "../../../src/chart/port";
import type { AdjustEvent } from "../../../src/data";
import { eventsMissing } from "../../../src/ui/extras/entries";
import type { SystemStatus } from "../../../src/data";
import { contractJson } from "../data/fixtures";

const event = (ex_date: string, kind?: AdjustEvent["kind"]): AdjustEvent => ({ ex_date, prev_close: 100, ref_price: 95, ...(kind && { kind }) });
const bars = (spans: [string, string][]) => spans.map(([firstDate, date]) => ({ firstDate, date }) as ChartBar);
const daily = bars(["2026-12-07", "2026-12-08", "2026-12-10"].map((d) => [d, d]));

describe("標記", () => {
  it("每種事件的標記字與說明；沒有種類時當作其他", () => {
    const kinds = ["cash_dividend", "stock_dividend", "cash_and_stock", "capital_reduction", "split", "other", undefined] as const;
    const texts = kinds.map((kind) => [placeEvents([event("2026-12-08", kind)], daily)[0]?.text, eventName(event("2026-12-08", kind))]);
    expect(texts).toEqual([
      ["息", "除息"],
      ["權", "除權"],
      ["權息", "除權息"],
      ["減", "減資"],
      ["割", "分割或面額變更"],
      ["他", "其他調整"],
      ["他", "其他調整"],
    ]);
  });

  it("標在除權息日那根；當天沒有 K 棒就標在下一根；範圍外的不標", () => {
    const marks = placeEvents([event("2026-12-09"), event("2026-12-07"), event("2026-12-01"), event("2026-12-11")], daily);
    expect(marks.map(({ index, events }) => [index, events.map((e) => e.ex_date)])).toEqual([
      [0, ["2026-12-07"]],
      [2, ["2026-12-09"]],
    ]);
  });

  it("週 K 同一根多筆合併，數字為筆數，依日期排列", () => {
    const weekly = bars([["2026-12-07", "2026-12-11"], ["2026-12-14", "2026-12-18"]]);
    const marks = placeEvents([event("2026-12-17", "split"), event("2026-12-15", "cash_dividend"), event("2026-12-08", "stock_dividend")], weekly);
    expect(marks.map((m) => [m.index, m.text, m.events.map((e) => e.ex_date)])).toEqual([
      [0, "權", ["2026-12-08"]],
      [1, "2", ["2026-12-15", "2026-12-17"]],
    ]);
  });

  it("間距小於 18 px 的兩個都只畫圓點", () => {
    expect(crowded([10, 27.9, 60, 78, 200])).toEqual([true, true, false, false, false]);
    expect(crowded([5])).toEqual([false]);
  });
});

it("未入庫：沒有 adj_event 或最後日期為空；狀態讀不到時不下判斷", () => {
  const status = contractJson<SystemStatus>("examples/api/system_status/valid_yellow.json");
  const table = { ...(status.tables[0] as SystemStatus["tables"][number]), table: "adj_event" };
  const ok = (tables: SystemStatus["tables"]) => eventsMissing({ kind: "ok", status: { ...status, tables } } as never);
  expect(ok(status.tables.filter((t) => t.table !== "adj_event"))).toBe(true);
  expect(ok([{ ...table, last_date: null }])).toBe(true);
  expect(ok([{ ...table, last_date: "2026-12-18" }])).toBe(false);
  expect(eventsMissing({ kind: "unreachable" } as never)).toBe(false);
});
