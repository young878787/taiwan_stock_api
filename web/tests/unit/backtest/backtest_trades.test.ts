import { describe, expect, it } from "vitest";

import { toCsv } from "../../../src/backtest/download";
import type { Trade } from "../../../src/backtest/format";
import { filterTrades, loadTrades, markersOf, sortTrades, tradeRows } from "../../../src/backtest/result/trades";
import { TRADES } from "./backtest_support";

const [closed, open] = TRADES as [Trade, Trade];
const loss: Trade = { ...closed, id: 3, symbol: "2317", name: "鴻海", net_profit_twd: -100, exit_reason: "stop_loss", exit_date: "2016-03-01" };
const all = [closed, open, loss];
const ids = (trades: Trade[]) => trades.map((t) => t.id);

describe("交易明細", () => {
  it("分頁抓到齊", async () => {
    const calls: unknown[] = [];
    const api = {
      getBacktestTrades: (jobId: string, query: { offset?: number; limit?: number } = {}) => {
        calls.push(query.offset);
        const items = all.slice(query.offset, (query.offset ?? 0) + 2);
        return Promise.resolve({ job_id: jobId, total: all.length, offset: query.offset ?? 0, limit: 2, items });
      },
    };
    const progress: number[] = [];
    const found = await loadTrades(api, "x", new AbortController().signal, (n) => progress.push(n));
    expect(ids(found.items)).toEqual([1, 2, 3]);
    expect(calls).toEqual([0, 2]);
    expect(progress).toEqual([2, 3]);
  });

  it("篩選：標的、輸贏、出場原因", () => {
    const by = (part: object) => ids(filterTrades(all, { text: "", outcome: "", reason: "", ...part }));
    expect(by({})).toEqual([1, 2, 3]);
    expect(by({ text: "鴻" })).toEqual([3]);
    expect(by({ text: "23" })).toEqual([1, 2, 3]);
    expect(by({ outcome: "win" })).toEqual([1]);
    expect(by({ outcome: "loss" })).toEqual([3]);
    expect(by({ outcome: "open" })).toEqual([2]);
    expect(by({ reason: "stop_loss" })).toEqual([3]);
  });

  it("排序：沒有賣出日的一律排最後", () => {
    expect(ids(sortTrades(all, { key: "exit_date", direction: 1 }))).toEqual([3, 1, 2]);
    expect(ids(sortTrades(all, { key: "exit_date", direction: -1 }))).toEqual([1, 3, 2]);
    expect(ids(sortTrades(all, { key: "net_profit_twd", direction: -1 }))).toEqual([1, 2, 3]);
  });

  it("CSV：欄位等寬、持倉中的賣出欄留空、特殊字元跳脫", () => {
    const rows = tradeRows([closed, open]);
    expect(new Set(rows.map((row) => row.length)).size).toBe(1);
    const lines = toCsv(rows).split("\r\n");
    expect(lines[0]).toMatch(/^\uFEFF編號,代碼,名稱/);
    expect(lines[1]).toContain("反向訊號");
    expect(lines[2]).toContain("持倉中");
    expect(toCsv([['a"b', "c,d", null]])).toBe('\uFEFF"a""b","c,d",\r\n');
  });

  it("標記：買點寫成交價，賣點加報酬與出場原因；持倉中沒有賣點", () => {
    expect(markersOf([closed, open])).toEqual([
      { date: "2016-02-02", kind: "entry", priceRaw: 142, label: "買 142.00" },
      { date: "2016-05-10", kind: "exit", priceRaw: 150, label: "賣 150.00｜+5.02%｜反向訊號" },
      { date: "2026-12-02", kind: "entry", priceRaw: 1500, label: "買 1,500.00" },
    ]);
  });
});
