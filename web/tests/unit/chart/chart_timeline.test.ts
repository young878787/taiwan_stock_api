import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { barTimestamp, buildBars } from "../../../src/chart/model/series";
import { createTimeline } from "../../../src/chart/model/timeline";
import { adjustSample, columnsOf, sample } from "./chart_support";

/** 日期換算不得隨瀏覽器時區漂移：兩個時區各跑一次。 */
const ZONES = [
  ["America/New_York", 240],
  ["Asia/Taipei", -480],
] as const;

const DAY = 86_400_000;

for (const [zone, offset] of ZONES) {
  describe(`Timeline（TZ=${zone}）`, () => {
    let previous: string | undefined;
    beforeAll(() => {
      previous = process.env.TZ;
      process.env.TZ = zone;
    });
    afterAll(() => {
      process.env.TZ = previous;
    });

    const daily = () => adjustSample().bars.date;

    it("時區確實切換了", () => {
      expect(new Date("2026-06-15T12:00:00Z").getTimezoneOffset()).toBe(offset);
    });

    it("K 棒時間戳落在同一天（本地與 UTC 皆然）", () => {
      for (const iso of daily()) {
        const ts = barTimestamp(iso);
        const local = new Date(ts);
        expect(local.getDate()).toBe(Number(iso.slice(8)));
        expect(new Date(ts).toISOString().slice(0, 10)).toBe(iso);
      }
    });

    it("範圍內：K 棒日對到自己，停牌日對到前一根", () => {
      const t = createTimeline(daily(), "1d");
      daily().forEach((iso, i) => {
        expect(t.indexOf(iso)).toBe(i);
        expect(t.dateAt(i)).toBe(iso);
      });
      // 2026-06-09 停牌
      expect(t.indexOf("2026-06-09")).toBe(daily().indexOf("2026-06-08"));
    });

    it("最後一根之後與第一根之前：以平日外插且可往返", () => {
      const t = createTimeline(daily(), "1d");
      // 06-15（一）之後的平日：16–19、22–26、29、30、07-01
      expect(t.indexOf("2026-07-01")).toBe(9 + 12);
      for (const k of [-20, -1, 10, 11, 40]) expect(t.indexOf(t.dateAt(k))).toBe(k);
      expect(t.dateAt(10)).toBe("2026-06-16");
      expect(t.dateAt(-1)).toBe("2026-05-29");
    });

    it("週末日期落在最後一根之後時不得蓋在最後一根上", () => {
      const t = createTimeline(["2026-06-12"], "1d");
      expect(t.indexOf("2026-06-13")).toBe(1);
      expect(t.indexOf("2026-06-15")).toBe(1);
    });

    it("週 K：錨點落在哪一桶就對到那根", () => {
      const meta = { adjust_events: sample().events, provisional_volume_date: null };
      const bars = buildBars(columnsOf(sample().bars), meta, "none", "1w");
      const t = createTimeline(
        bars.map((b) => b.date),
        "1w",
      );
      // 2025-12-29～2026-01-02 同桶（跨年）
      expect(t.indexOf("2025-12-29")).toBe(1);
      expect(t.indexOf("2026-01-02")).toBe(1);
      // 2026-01-19 整週無成交 → 沒有該桶，對到前一桶
      expect(t.indexOf("2026-01-20")).toBe(t.indexOf("2026-01-09"));
      // 最後一桶未走完：同週的週五仍是最後一根
      expect(t.indexOf("2026-02-06")).toBe(bars.length - 1);
      // 之後的週
      expect(t.indexOf("2026-02-11")).toBe(bars.length);
      expect(t.dateAt(bars.length)).toBe("2026-02-13");
      expect(t.indexOf(t.dateAt(bars.length + 5))).toBe(bars.length + 5);
      expect(t.indexOf(t.dateAt(-3))).toBe(-3);
    });

    it("月 K：外插取該月最後一個平日", () => {
      const t = createTimeline(["2026-01-30", "2026-02-26"], "1mo");
      expect(t.indexOf("2026-02-02")).toBe(1);
      expect(t.dateAt(2)).toBe("2026-03-31");
      expect(t.dateAt(3)).toBe("2026-04-30");
      expect(t.dateAt(-1)).toBe("2025-12-31");
      expect(t.indexOf("2026-04-01")).toBe(3);
    });

    it("圖表外插的時間戳換回同一套日期", () => {
      const dayLine = createTimeline(daily(), "1d");
      const last = barTimestamp(daily()[9] as string);
      // klinecharts 對日週期以日曆天外插
      expect(dayLine.dateOfTimestamp(last + 3 * DAY)).toBe(dayLine.dateAt(12));
      expect(dayLine.dateOfTimestamp(barTimestamp("2026-06-03"))).toBe("2026-06-03");
      expect(dayLine.dateOfTimestamp(barTimestamp("2026-06-01") - 2 * DAY)).toBe(dayLine.dateAt(-2));

      const months = createTimeline(["2026-01-30", "2026-02-26"], "1mo");
      const march = new Date(barTimestamp("2026-02-26"));
      march.setMonth(march.getMonth() + 1);
      expect(months.dateOfTimestamp(march.getTime())).toBe("2026-03-31");
    });
  });
}
