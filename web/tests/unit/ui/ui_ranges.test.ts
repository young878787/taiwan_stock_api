import { describe, expect, it } from "vitest";

import { rangeStart } from "../../../src/ui/state/ranges";

describe("顯示區間的起始日", () => {
  it.each([
    ["2026-12-18", 1, "2026-11-18"],
    ["2026-03-31", 1, "2026-02-28"],
    ["2028-03-31", 1, "2028-02-29"],
    ["2026-01-15", 3, "2025-10-15"],
    ["2026-12-18", 12, "2025-12-18"],
    ["2026-12-18", 60, "2021-12-18"],
    ["2026-12-18", "ytd", "2026-01-01"],
  ] as const)("%s 往回 %s → %s", (last, span, expected) => {
    expect(rangeStart(last, span)).toBe(expected);
  });
});
