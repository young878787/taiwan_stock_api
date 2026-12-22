import { describe, expect, it } from "vitest";

import { positionOutcome, type OutcomeInput } from "../../../../src/chart/model/drawing/outcome";
import { days, type Day } from "./drawing_support";

const LONG: OutcomeInput = {
  side: "long",
  entry: 100,
  target: 110,
  stop: 95,
  entryDate: "2026-06-01",
  endDate: "2026-06-30",
};
const SHORT: OutcomeInput = { ...LONG, side: "short", target: 90, stop: 105 };
const ENTRY: Day = ["2026-06-01", 101, 99, 100];
const outcome = (input: OutcomeInput, rows: Day[], events: Parameters<typeof positionOutcome>[2] = []) =>
  positionOutcome(input, days(rows), events);

describe("部位進場後的結果（日 K 判定）", () => {
  it("做多：先到停利／先到停損，結束價為該價位", () => {
    expect(outcome(LONG, [ENTRY, ["2026-06-02", 104, 98, 103], ["2026-06-03", 110, 103, 108]])).toEqual({
      kind: "target",
      date: "2026-06-03",
      price: 110,
    });
    expect(outcome(LONG, [ENTRY, ["2026-06-02", 104, 95, 96], ["2026-06-03", 120, 96, 118]])).toEqual({
      kind: "stop",
      date: "2026-06-02",
      price: 95,
    });
  });

  it("做空方向相反", () => {
    expect(outcome(SHORT, [ENTRY, ["2026-06-02", 104, 90, 92]])).toMatchObject({ kind: "target", price: 90 });
    expect(outcome(SHORT, [ENTRY, ["2026-06-02", 105, 98, 104]])).toMatchObject({ kind: "stop", price: 105 });
  });

  it("同一根兩邊都碰到：不判定先後", () => {
    expect(outcome(LONG, [ENTRY, ["2026-06-02", 111, 94, 105]])).toEqual({ kind: "ambiguous", date: "2026-06-02", price: 105 });
    expect(outcome(SHORT, [ENTRY, ["2026-06-02", 106, 89, 105]])?.kind).toBe("ambiguous");
  });

  it("進場當天就碰到：高低點可能在進場之前，同樣不判定", () => {
    expect(outcome(LONG, [["2026-06-01", 112, 99, 100], ["2026-06-02", 101, 90, 92]])).toMatchObject({
      kind: "ambiguous",
      date: "2026-06-01",
    });
  });

  it("都沒碰到：走到最後一根", () => {
    expect(outcome(LONG, [ENTRY, ["2026-06-02", 104, 97, 103], ["2026-06-03", 105, 99, 101]])).toEqual({
      kind: "open",
      date: "2026-06-03",
      price: 101,
    });
  });

  it("只看到部位右緣為止", () => {
    const rows: Day[] = [ENTRY, ["2026-06-02", 104, 97, 103], ["2026-06-03", 111, 103, 110]];
    expect(outcome({ ...LONG, endDate: "2026-06-02" }, rows)).toMatchObject({ kind: "open", date: "2026-06-02" });
  });

  it("進場日停牌：由下一個交易日看起；還沒有資料為 null", () => {
    expect(outcome({ ...LONG, entryDate: "2026-06-06" }, [ENTRY, ["2026-06-08", 111, 100, 110]])).toMatchObject({
      kind: "target",
      date: "2026-06-08",
    });
    expect(outcome({ ...LONG, entryDate: "2026-07-01", endDate: "2026-07-30" }, [ENTRY])).toBeNull();
  });

  describe("除權息", () => {
    // 前收 100、除息 8 元：參考價 92
    const event = { ex_date: "2026-06-03", prev_close: 100, ref_price: 92 };

    it("除息缺口跌破停損價不算停損；還原後真的跌破才算", () => {
      const rows: Day[] = [ENTRY, ["2026-06-02", 101, 99, 100], ["2026-06-03", 93, 91, 92]];
      expect(outcome(LONG, rows)?.kind).toBe("stop");
      expect(outcome(LONG, rows, [event])).toEqual({ kind: "open", date: "2026-06-03", price: 100 });
      // 95 × 0.92 ＝ 87.4
      const fallen: Day[] = [...rows, ["2026-06-04", 90, 87.4, 88]];
      expect(outcome(LONG, fallen, [event])).toEqual({ kind: "stop", date: "2026-06-04", price: 95 });
    });

    it("做空不因除息缺口而停利", () => {
      const rows: Day[] = [ENTRY, ["2026-06-02", 101, 99, 100], ["2026-06-03", 92, 89, 91]];
      expect(outcome(SHORT, rows)?.kind).toBe("target");
      expect(outcome(SHORT, rows, [event])?.kind).toBe("open");
    });

    it("進場當天除息：成交價已是除息後，不再還原；進場前與未到的事件不影響", () => {
      const rows: Day[] = [ENTRY, ["2026-06-02", 104, 95, 96]];
      const others = [
        { ex_date: "2026-05-01", prev_close: 100, ref_price: 50 },
        { ...event, ex_date: "2026-06-01" },
        { ...event, ex_date: "2026-06-10" },
      ];
      expect(outcome(LONG, rows, others)).toMatchObject({ kind: "stop", date: "2026-06-02" });
    });

    it("多次除權息連乘，事件順序不拘", () => {
      const second = { ex_date: "2026-06-04", prev_close: 92, ref_price: 46 };
      const rows: Day[] = [ENTRY, ["2026-06-03", 93, 91, 92], ["2026-06-04", 47, 45, 46]];
      const result = outcome(LONG, rows, [second, event]);
      expect(result?.kind).toBe("open");
      expect(result?.price).toBeCloseTo(100, 9);
    });
  });
});
