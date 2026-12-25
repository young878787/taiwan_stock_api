/** 盤中行情與分K 的假 API；攔截器不能串流，後續變動改由分頁間的轉發頻道送進去。 */
import type { Page } from "@playwright/test";

import type { IntradayBarsResponse, LiveQuote, LiveQuotesResponse } from "../../../src/data";
import type { Dataset } from "../chart_mock";
import { OWNER } from "../shell/shell_mock";

type Row = [clock: string, open: number, high: number, low: number, close: number, volume: number, complete?: boolean];

export interface LiveMock {
  /** 今天（資料最後一天的下一個平日）與前收。 */
  today: string;
  prev: number;
  status: LiveQuotesResponse["status"];
  quotes: Map<string, LiveQuote>;
  /** 每檔的 15 分K（前一交易日整天＋今天已走到的）。 */
  intraday: Map<string, IntradayBarsResponse>;
  focus: string[];
  /** 更新一檔並推送給頁面。 */
  push(page: Page, symbol: string, changes: Partial<LiveQuote>): Promise<void>;
}

const nextWeekday = (iso: string): string => {
  const day = new Date(`${iso}T00:00:00Z`);
  do day.setUTCDate(day.getUTCDate() + 1);
  while (day.getUTCDay() % 6 === 0);
  return day.toISOString().slice(0, 10);
};

const clocks = Array.from({ length: 18 }, (_, i) => `${String(9 + Math.floor(i / 4)).padStart(2, "0")}:${String((i % 4) * 15).padStart(2, "0")}`);

export function intradayOf(symbol: string, days: { day: string; rows: Row[] }[], live_date: string | null): IntradayBarsResponse {
  const all = days.flatMap(({ day, rows }) => rows.map(([clock, ...rest]) => [`${day}T${clock}`, ...rest] as Row));
  return {
    schema_version: 1,
    symbol,
    interval: "15m",
    data_version: "2008-04-18+00000000",
    live_date,
    columns: {
      time: all.map((r) => r[0]),
      open: all.map((r) => r[1]),
      high: all.map((r) => r[2]),
      low: all.map((r) => r[3]),
      close: all.map((r) => r[4]),
      volume_shares: all.map((r) => r[5]),
      complete: all.map((r) => r[6] ?? true),
    },
  };
}

export async function mockLive(page: Page, data: Dataset): Promise<LiveMock> {
  const last = data.tail.at(-1) as Dataset["tail"][number];
  const today = nextWeekday(last.date);
  const prev = last.close;
  const at = (offset: number) => Math.round((prev + offset) * 100) / 100;
  const whole: Row[] = clocks.map((clock, i) => [clock, at(-i / 10), at(-i / 10 + 0.3), at(-i / 10 - 0.3), at(-i / 10 - 0.1), 100_000]);
  const morning: Row[] = [["09:00", at(1), at(2), at(0.5), at(1.5), 400_000], ["09:15", at(1.5), at(1.8), at(1), at(1.2), 200_000, false], ["09:30", at(1.2), at(1.4), at(1.1), at(1.3), 50_000]];
  const quote: LiveQuote = {
    symbol: data.symbol,
    date: today,
    time: `${today}T09:31:05+08:00`,
    open: at(1),
    high: at(2),
    low: at(0.5),
    close: at(1.3),
    base: prev,
    prev_close: prev,
    volume_shares: 650_000,
    bar: { time: `${today}T09:30`, open: at(1.2), high: at(1.4), low: at(1.1), close: at(1.3), volume_shares: 50_000, complete: true },
  };
  const mock: LiveMock = {
    today,
    prev,
    status: { state: "live", reason: null, as_of: quote.time, delay_s: 6 },
    quotes: new Map([[data.symbol, quote]]),
    intraday: new Map([[data.symbol, intradayOf(data.symbol, [{ day: last.date, rows: whole }, { day: today, rows: morning }], today)]]),
    focus: [],
    async push(target, symbol, changes) {
      const next = { ...(mock.quotes.get(symbol) as LiveQuote), ...changes };
      mock.quotes.set(symbol, next);
      await target.evaluate(
        ([name, message]) => {
          const channel = new BroadcastChannel(name);
          channel.postMessage(message);
          channel.close();
        },
        [`kstock-events-${OWNER.user_id}`, { type: "quote", quotes: reply([symbol]) }] as const,
      );
    },
  };
  const reply = (symbols: readonly string[]): LiveQuotesResponse => ({
    schema_version: 1,
    status: mock.status,
    quotes: symbols.flatMap((symbol) => mock.quotes.get(symbol) ?? []),
  });

  await page.route("**/api/v2/live/quotes?*", (route) => route.fulfill({ json: reply(new URL(route.request().url()).searchParams.get("symbols")?.split(",") ?? []) }));
  await page.route("**/api/v2/live/focus", (route) => {
    const { symbol } = route.request().postDataJSON() as { symbol: string };
    mock.focus.push(symbol);
    return route.fulfill({ json: reply([symbol]) });
  });
  await page.route("**/api/v2/bars/*/intraday", (route) => {
    const symbol = new URL(route.request().url()).pathname.split("/").at(-2) as string;
    return route.fulfill({ json: mock.intraday.get(symbol) ?? intradayOf(symbol, [], null) });
  });
  return mock;
}
