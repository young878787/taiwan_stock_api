/** 圖層順序、座標編輯、色彩、浮動位置與摘要。 */
import { describe, expect, it } from "vitest";

import { opacityOf, SWATCHES, withOpacity } from "../../../../src/ui/drawing/colors";
import { clampSpot } from "../../../../src/ui/drawing/floating";
import { byLayer, moveToLayer } from "../../../../src/ui/drawing/layers";
import { editPoint, tradingDay } from "../../../../src/ui/drawing/points";
import { SHORTCUTS, keyText, toolKey } from "../../../../src/ui/drawing/shortcuts";
import { describe as summary, firstTab, TRAITS } from "../../../../src/ui/drawing/tools";
import { TOOL_GROUPS, toolName } from "../../../../src/ui/format/labels";
import { contractJson } from "../../chart/chart_support";
import { line } from "./fake_chart";

const ids = (items: readonly { id: string }[]) => items.map((item) => item.id).join("");

describe("圖層順序", () => {
  const stack = (...zs: number[]) => zs.map((z, i) => line({ id: "abcdef"[i] as string, ...(z !== 0 && { z }) }));

  it("z 大的在上，相同時後建立的在上", () => {
    expect(ids(byLayer(stack(0, 2, 0, -1)))).toBe("dacb");
  });

  it("任意移動後的順序都正確，其他線的相對順序不變", () => {
    for (const items of [stack(0, 0, 0, 0), stack(3, 1, 1, 2), stack(-1, 5, 5, 0)]) {
      const order = ids(byLayer(items));
      for (const id of order) {
        for (let index = 0; index < items.length; index++) {
          const rest = order.replace(id, "");
          const next = moveToLayer(items, id, index);
          expect(ids(byLayer(next))).toBe(rest.slice(0, index) + id + rest.slice(index));
          expect(ids(next)).toBe(ids(items));
        }
      }
    }
  });

  it("只改必要的幾條；沒有移動時原樣回傳", () => {
    const items = stack(0, 0, 0, 0);
    const changed = (next: readonly unknown[]) => next.filter((item, i) => item !== items[i]).length;
    expect(changed(moveToLayer(items, "d", 0))).toBe(1);
    expect(changed(moveToLayer(items, "a", 3))).toBe(1);
    expect(moveToLayer(items, "b", 1)).toBe(items);
    expect(moveToLayer(items, "?", 1)).toBe(items);
  });
});

describe("改座標", () => {
  const days = ["2026-01-05", "2026-01-06", "2026-01-09"];
  const { points } = line();

  it("不是交易日取前一個交易日；資料範圍外維持原樣", () => {
    expect(tradingDay("2026-01-08", days)).toBe("2026-01-06");
    expect(tradingDay("2026-01-09", days)).toBe("2026-01-09");
    expect(tradingDay("2027-01-01", days)).toBe("2027-01-01");
    expect(tradingDay("2026-01-08", [])).toBe("2026-01-08");
  });

  it("一般線條：只改那一點，價格不吸附", () => {
    expect(editPoint("trend_line", points, 1, { price: 101.23456 }, days, "stock")).toEqual([points[0], { time: "2026-01-09", price_raw: 101.2346 }]);
  });

  it("只改價格保留手繪位移，改日期就歸零", () => {
    const shifted = [{ time: "2026-01-05", price_raw: 100, offset: 0.3 }];
    expect(editPoint("text", shifted, 0, { price: 90 }, days, "stock")).toEqual([{ time: "2026-01-05", price_raw: 90, offset: 0.3 }]);
    expect(editPoint("text", shifted, 0, { time: "2026-01-06" }, days, "stock")).toEqual([{ time: "2026-01-06", price_raw: 100 }]);
  });

  it("部位：價格吸附升降單位，目標與停損的日期一起動", () => {
    const position = [
      { time: "2026-01-05", price_raw: 100 },
      { time: "2026-01-06", price_raw: 120 },
      { time: "2026-01-06", price_raw: 95 },
    ];
    expect(editPoint("long_position", position, 1, { price: 123.4 }, days, "stock")?.[1]?.price_raw).toBe(123.5);
    expect(editPoint("long_position", position, 1, { time: "2026-01-09" }, days, "stock")?.map((p) => p.time)).toEqual(["2026-01-05", "2026-01-09", "2026-01-09"]);
    expect(editPoint("long_position", position, 0, { time: "2026-01-06" }, days, "stock")?.map((p) => p.time)).toEqual(["2026-01-06", "2026-01-06", "2026-01-06"]);
  });

  it("清空、負數、不完整的日期都不接受", () => {
    for (const edit of [{ price: NaN }, { price: 0 }, { price: -3 }, { time: "" }, { time: "0002-01-01" }]) {
      expect(editPoint("trend_line", points, 0, edit, days, "stock")).toBeNull();
    }
    expect(editPoint("trend_line", points, 5, { price: 1 }, days, "stock")).toBeNull();
  });
});

it("填色的不透明度與色碼互換", () => {
  expect(withOpacity("#4C6EF5", 15)).toBe("#4c6ef526");
  expect(withOpacity("#4c6ef526", 100)).toBe("#4c6ef5ff");
  expect([opacityOf("#4c6ef526"), opacityOf("#4c6ef5"), opacityOf("#4c6ef500")]).toEqual([15, 100, 0]);
  expect(new Set(SWATCHES.map(([, color]) => color)).size).toBe(SWATCHES.length);
});

it("浮動列限制在圖表區內；圖表區比它小時靠左上", () => {
  const own = { width: 200, height: 40 };
  expect(clampSpot({ x: 900, y: -50 }, { width: 800, height: 500 }, own)).toEqual({ x: 592, y: 8 });
  expect(clampSpot({ x: 50, y: 50 }, { width: 100, height: 500 }, own)).toEqual({ x: 8, y: 50 });
});

describe("工具表", () => {
  const schema = contractJson<{ $defs: { item: { properties: { tool: { enum: string[] } } } } }>("drawing.schema.json");
  const tools = schema.$defs.item.properties.tool.enum;

  it("契約的每種工具都在工具列恰好一次，也都有名稱與特性", () => {
    const listed = TOOL_GROUPS.flatMap((group) => group.sections.flatMap((section) => section.tools));
    expect([...listed].sort()).toEqual([...tools].sort());
    for (const tool of listed) {
      expect(toolName(tool)).not.toBe(tool);
      expect(TRAITS[tool]).toBeDefined();
      expect(["content", "style", "points"]).toContain(firstTab(tool));
    }
  });

  it("清單摘要", () => {
    expect(summary(line())).toBe("2026-01-05 100 → 2026-01-09 110");
    expect(summary(line({}, "horizontal_line"))).toBe("100");
    expect(summary(line({}, "vertical_line"))).toBe("2026-01-05");
    expect(summary(line({}, "brush"))).toBe("2026-01-05 → 2026-01-09");
    expect(summary(line({ text: "突破" }, "text"))).toBe("突破｜2026-01-05");
  });

  it("快捷鍵的顯示：Windows 與 Mac", () => {
    expect(keyText("Ctrl+Alt+H", false)).toBe("Ctrl+Alt+H");
    expect(keyText("Ctrl+Alt+H", true)).toBe("⌘⌥H");
    expect(toolKey("rectangle")).toBe("Alt+Shift+R");
    expect(toolKey("brush")).toBeUndefined();
    const keys = SHORTCUTS.flatMap((group) => group.keys.map(([key]) => key));
    expect(new Set(keys).size).toBe(keys.length);
  });
});
