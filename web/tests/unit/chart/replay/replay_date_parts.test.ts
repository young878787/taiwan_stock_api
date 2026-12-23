import { describe, expect, it } from "vitest";

import { useUtcParts, utcParts } from "../../../../src/chart/kline/replay/date_parts";
import { barTimestamp } from "../../../../src/chart/model/series";

/** 函式庫建立格式化物件時用的選項。 */
const create = () =>
  new Intl.DateTimeFormat("en", {
    hour12: false,
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });

describe("時間戳拆解", () => {
  it("與 Intl 的結果相同（年月日時分秒）", () => {
    const wanted = (parts: Intl.DateTimeFormatPart[]) => Object.fromEntries(parts.filter((p) => p.type !== "literal").map((p) => [p.type, p.value]));
    const format = create();
    for (const iso of ["2003-08-01", "2024-02-29", "2026-12-31", "2027-01-01"]) {
      const date = new Date(barTimestamp(iso));
      expect(wanted(utcParts(date))).toEqual(wanted(format.formatToParts(date)));
    }
  });

  it("只換這一個物件，重複呼叫無害", () => {
    const format = create();
    useUtcParts(format);
    useUtcParts(format);
    expect(format.formatToParts).toBe(utcParts);
    expect(create().formatToParts).not.toBe(utcParts);
  });
});
