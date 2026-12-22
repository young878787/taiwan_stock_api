/** 跳到日期與區間的說明文字。 */
import { describe, expect, it } from "vitest";

import { dateNotice, rangeNotice, rangeProblem, type GotoContext } from "../../../src/ui/nav/goto";

const daily: GotoContext = {
  bars: ["2026-02-25", "2026-02-26", "2026-03-02", "2026-03-03"].map((date) => ({ date, firstDate: date })),
  interval: "1d",
  replaying: false,
};
const weekly: GotoContext = {
  bars: [
    { firstDate: "2026-02-02", date: "2026-02-06" },
    { firstDate: "2026-02-23", date: "2026-02-26" },
  ],
  interval: "1w",
  replaying: false,
};

describe("dateNotice", () => {
  it("落點相同時不通知", () => expect(dateNotice("2026-02-26", "2026-02-26", daily)).toBe(""));
  it("週末說休市", () => expect(dateNotice("2026-02-28", "2026-02-26", daily)).toBe("2026-02-28 休市，已移到 2026-02-26"));
  it("平日沒有 K 棒可能是停牌，不說休市", () => expect(dateNotice("2026-02-27", "2026-02-26", daily)).toBe("2026-02-27 沒有交易，已移到 2026-02-26"));
  it("頭尾夾住時說資料範圍", () => {
    expect(dateNotice("2020-01-01", "2026-02-25", daily)).toBe("資料從 2026-02-25 開始");
    expect(dateNotice("2030-01-01", "2026-03-03", daily)).toBe("資料到 2026-03-03");
  });
  it("重播中不透露之後還有資料", () => expect(dateNotice("2026-03-10", "2026-03-03", { ...daily, replaying: true })).toBe("重播只到 2026-03-03"));
  it("週 K 落在包含該日的那根就不通知；整週沒有交易才說明", () => {
    expect(dateNotice("2026-02-24", "2026-02-26", weekly)).toBe("");
    expect(dateNotice("2026-02-11", "2026-02-06", weekly)).toBe("2026-02-11 那一週沒有交易，已移到 2026-02-06");
    // 首根的第一個交易日之前才算早於資料
    expect(dateNotice("2026-02-01", "2026-02-06", weekly)).toBe("資料從 2026-02-02 開始");
  });
});

describe("區間", () => {
  it("起晚於迄才擋；同一天可以", () => {
    expect(rangeProblem("2026-03-02", "2026-03-01")).toBe("起日要早於迄日");
    expect(rangeProblem("2026-03-01", "2026-03-01")).toBe("");
    expect(rangeProblem("", "2026-03-01")).toBe("");
  });
  it("放不下時建議換較長的週期", () => {
    expect(rangeNotice("2026-02-25", "2026-03-03", false, daily)).toBe("區間太長，請改用週 K 或月 K");
    expect(rangeNotice("2026-02-25", "2026-03-03", false, weekly)).toBe("區間太長，請改用月 K");
  });
  it("兩端都超出時各說一次", () => {
    expect(rangeNotice("2000-01-01", "2030-01-01", true, daily)).toBe("資料從 2026-02-25 開始；資料到 2026-03-03");
    expect(rangeNotice("2029-01-01", "2030-01-01", true, daily)).toBe("資料到 2026-03-03");
    expect(rangeNotice("2026-02-25", "2026-03-03", true, daily)).toBe("");
  });
});
