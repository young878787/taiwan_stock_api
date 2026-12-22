/** 步進：追加路徑的結果必須與「從頭以該日重建」逐值相同，時間軸在 K 棒出現前後不位移。 */
import { describe, expect, it } from "vitest";

import { barTimestamp, buildBars } from "../../../../src/chart/model/series";
import { createReplay } from "../../../../src/chart/model/replay/replay";
import { createTimeline } from "../../../../src/chart/model/timeline";
import type { ChartBar } from "../../../../src/chart/port";
import { emptyColumns, isoToDays, MISSING_PRICE } from "../../../../src/data";
import { ADJUSTS, daily, INTERVALS, output, replayAt, sourceOf, tradedDates } from "./replay_support";

const data = daily(23, 260);
const dates = tradedDates(data);

/** 圖表函式庫的規則：時間戳等於最後一根＝更新，較大＝追加，較小＝忽略。 */
function applyTo(drawn: { timestamp: number; bar: ChartBar }[], timestamp: number, bar: ChartBar): void {
  const last = drawn.at(-1)?.timestamp ?? 0;
  if (timestamp > last) drawn.push({ timestamp, bar });
  else if (timestamp === last) drawn[drawn.length - 1] = { timestamp, bar };
}

describe("前進到底再退回開頭，每一步都等於從頭重建", () => {
  for (const interval of INTERVALS) {
    for (const adjust of ADJUSTS) {
      it(`${interval}・${adjust}`, () => {
        const replay = replayAt(data, dates[10] as string, interval, adjust);
        const all = () => replay.bars.map((bar, i) => ({ timestamp: replay.timestampAt(i), bar }));
        let drawn = all();
        const kinds = new Set<string>();
        const check = () => {
          const fresh = replayAt(data, replay.state.date, interval, adjust);
          expect(output(data, replay, interval, adjust)).toEqual(output(data, fresh, interval, adjust));
          expect(replay.events).toEqual(fresh.events);
          expect(drawn).toEqual(all());
        };
        for (let move = replay.step(1); move; move = replay.step(1)) {
          kinds.add(move.kind);
          if (move.kind === "reload") drawn = all();
          else for (let i = move.from; i < replay.bars.length; i++) applyTo(drawn, replay.timestampAt(i), replay.bars[i] as ChartBar);
          check();
        }
        expect(replay.state.atEnd).toBe(true);
        expect([...kinds].sort()).toEqual(adjust === "forward" ? ["append", "reload"] : ["append"]);
        // 走到底＝沒有重播時的畫面
        expect(replay.bars).toEqual(buildBars(data.columns, data.meta, adjust, interval));

        while (replay.step(-1)) {
          drawn = all();
          check();
        }
        expect(replay.bars).toHaveLength(1);
      });
    }
  }

  it("一次走多根與逐根走結果相同", () => {
    for (const interval of INTERVALS) {
      const once = replayAt(data, dates[40] as string, interval, "forward");
      const each = replayAt(data, dates[40] as string, interval, "forward");
      once.step(5);
      for (let i = 0; i < 5; i++) each.step(1);
      expect(output(data, once, interval, "forward")).toEqual(output(data, each, interval, "forward"));
    }
  });
});

describe("重播日的取法", () => {
  it("非交易日取前一個交易日，超出範圍夾到頭尾", () => {
    const at = (date: string) => replayAt(data, date, "1d", "none").state;
    expect(at("1990-01-01")).toEqual({ date: dates[0], atEnd: false });
    expect(at("2099-01-01")).toMatchObject({ atEnd: true });
    const friday = dates.find((d, i) => i > 20 && isoToDays(dates[i + 1] as string) - isoToDays(d) >= 3) as string;
    const saturday = new Date((isoToDays(friday) + 1) * 86_400_000).toISOString().slice(0, 10);
    expect(at(saturday).date >= friday && at(saturday).date < saturday).toBe(true);
  });

  it("週 K：在週中前進一根先走完這一週，後退一根回到上一週收盤", () => {
    const full = buildBars(data.columns, data.meta, "none", "1w");
    const week = full.find((b, i) => i > 5 && isoToDays(b.date) - isoToDays(b.firstDate) >= 3) as ChartBar;
    const middle = dates.find((d) => d > week.firstDate && d < week.date) as string;
    const forward = replayAt(data, middle, "1w", "none");
    expect(forward.bars.at(-1)?.date).toBe(middle);
    expect(forward.step(1)).toEqual({ kind: "append", from: full.indexOf(week) });
    expect(forward.state.date).toBe(week.date);
    const back = replayAt(data, middle, "1w", "none");
    back.step(-1);
    expect(back.state.date).toBe(full[full.indexOf(week) - 1]?.date);
  });

  it("沒有任何成交價時不能重播", () => {
    expect(createReplay({ ...sourceOf(data, "1d", "none"), columns: emptyColumns() }, "2025-05-05")).toBeNull();
    const columns = structuredClone(data.columns);
    for (const key of ["open", "high", "low", "close"] as const) columns[key].fill(MISSING_PRICE);
    expect(createReplay({ ...sourceOf(data, "1d", "none"), columns }, "2025-05-05")).toBeNull();
  });
});

describe("時間軸用完整交易日期", () => {
  for (const interval of INTERVALS) {
    it(`${interval}：未來錨點的位置在 K 棒出現前後相同，座標軸日期也對得上`, () => {
      const full = createTimeline(
        buildBars(data.columns, data.meta, "none", interval).map((b) => b.date),
        interval,
      );
      const replay = replayAt(data, dates[120] as string, interval, "none");
      for (const date of dates) expect(replay.timeline.indexOf(date)).toBe(full.indexOf(date));

      const last = replay.bars.length - 1;
      expect(replay.timeline.dateAt(last)).toBe(replay.state.date);
      expect(replay.timeline.dateOfTimestamp(replay.timestampAt(last))).toBe(replay.state.date);
      expect(replay.timeline.dateOfTimestamp(replay.timestampAt(3))).toBe(full.dateAt(3));
      // 函式庫把未來的格子外插成「最後一根＋N 個曆日／週」，軸上要顯示那一格真正的交易日
      const span = { "1d": 1, "1w": 7, "1mo": 0 }[interval] * 86_400_000;
      if (span > 0) {
        for (let k = 1; k <= 6; k++) expect(replay.timeline.dateOfTimestamp(replay.timestampAt(last) + k * span)).toBe(full.dateAt(last + k));
      }
      expect(barTimestamp(full.dateAt(last))).toBe(replay.timestampAt(last));
    });
  }
});
