import { describe, expect, it } from "vitest";

import type { DrawingTool } from "../../../../src/chart/port";
import type { DisplayPoint } from "../../../../src/chart/model/drawing/drawings";
import { channelOffset, defaultPosition, dragHandle, magnet, shiftAnchor, snapPoint, translate } from "../../../../src/chart/model/drawing/edit";
import { days, frame, weekdays, type Day } from "./drawing_support";

const p = (dataIndex: number, value: number): DisplayPoint => ({ dataIndex, value });
const f = frame();
const log = frame("log");
const bars = days(weekdays(60).map((date): Day => [date, 152, 148, 150]));

describe("磁吸與 Shift", () => {
  const bar = { ...bars[0], open: 149, high: 160, low: 140, close: 155 } as (typeof bars)[number];

  it("強磁吸取最近的開高低收；弱磁吸只在附近才吸附", () => {
    expect(magnet(158, bar, "strong", f)).toBe(160);
    expect(magnet(100, bar, "strong", f)).toBe(140);
    // 1 元＝4px：差 2 元吸附、差 10 元不動
    expect(magnet(138, bar, "weak", f)).toBe(140);
    expect(magnet(130, bar, "weak", f)).toBe(130);
    expect(magnet(158, bar, "off", f)).toBe(158);
    expect(magnet(158, undefined, "strong", f)).toBe(158);
  });

  it("游標落在整根；Shift 水平時價格與參考點完全相同", () => {
    expect(snapPoint({ x: 108, y: 200 }, f, { mode: "off", bars })).toEqual(p(10, 150));
    expect(snapPoint({ x: 208, y: 210 }, f, { mode: "strong", bars, anchor: p(3, 151.23) })).toEqual(p(20, 151.23));
    expect(snapPoint({ x: 36, y: 380 }, f, { mode: "off", bars, anchor: p(3, 150) })).toEqual(p(3, 105));
    const diagonal = snapPoint({ x: 105, y: 290 }, f, { mode: "off", bars, anchor: p(0, 150) });
    expect(f.y(diagonal.value) - 200).toBeCloseTo(100, 9);
  });

  it("拖把手按 Shift 的參考點是另一端", () => {
    const box = [p(1, 110), p(5, 120)];
    expect(shiftAnchor("rectangle", box, "x0y1")).toEqual(p(5, 110));
    expect(shiftAnchor("rectangle", box, "x0")).toBeUndefined();
    expect(shiftAnchor("trend_line", box, "0")).toEqual(box[1]);
    expect(shiftAnchor("long_position", [...box, p(5, 100)], "target")).toBeUndefined();
  });
});

describe("拖動", () => {
  it.each([["線性", f], ["對數", log]] as const)("整條平移後形狀不變（%s）", (_, fr) => {
    const moved = translate("trend_line", [p(1, 110), p(9, 180)], 42, 17, fr);
    expect(moved.map((m) => m.dataIndex)).toEqual([5, 13]);
    expect(fr.y(moved[0]?.value ?? 0) - fr.y(110)).toBeCloseTo(17, 9);
    expect(fr.y(moved[1]?.value ?? 0) - fr.y(180)).toBeCloseTo(17, 9);
  });

  it("只有手繪以小數根平移；水平移動不改價格", () => {
    expect(translate("brush", [p(1.5, 110)], 42, 0, f)).toEqual([p(5.7, 110)]);
    expect(translate("arrow", [p(1, 110)], 44, 0, f)).toEqual([p(5, 110)]);
  });

  describe.each([["線性", f], ["對數", log]] as const)("平行通道（%s）", (_, fr) => {
    const channel = [p(10, 150), p(30, 170), p(20, 130)];
    const width = channelOffset(channel, fr);
    const drag = (key: string, to: DisplayPoint) => dragHandle("parallel_channel", channel, key, to, fr, 0.1);

    it("拖端點改斜率，寬度不變", () => {
      const next = drag("b", p(35, 180));
      expect(next[0]).toEqual(channel[0]);
      expect(next[1]).toEqual(p(35, 180));
      expect(channelOffset(next, fr)).toBeCloseTo(width, 6);
      const opposite = drag("a2", p(8, 120));
      expect(opposite[1]).toEqual(channel[1]);
      expect(opposite[0]?.dataIndex).toBe(8);
      expect(fr.y(opposite[0]?.value ?? 0) + width).toBeCloseTo(fr.y(120), 6);
      expect(channelOffset(opposite, fr)).toBeCloseTo(width, 6);
    });

    it("拖對邊中點改寬度，第一條邊不動；拖近邊中點，對邊不動", () => {
      const far = drag("far", p(20, 120));
      expect(far.slice(0, 2)).toEqual(channel.slice(0, 2));
      expect(channelOffset(far, fr)).toBeGreaterThan(width);
      const near = drag("near", p(20, 165));
      expect(fr.y(near[2]?.value ?? 0)).toBeCloseTo(fr.y(130), 6);
      expect(channelOffset(near, fr)).not.toBeCloseTo(width, 1);
    });
  });

  it("方框四角與四邊各自移動", () => {
    const box = [p(1, 110), p(5, 120)];
    expect(dragHandle("rectangle", box, "x1y0", p(8, 105), f, 0.1)).toEqual([p(1, 105), p(8, 120)]);
    expect(dragHandle("ellipse", box, "x0", p(3, 999), f, 0.1)).toEqual([p(3, 110), p(5, 120)]);
    expect(dragHandle("rectangle", box, "y1", p(3, 130), f, 0.1)).toEqual([p(1, 110), p(5, 130)]);
  });
});

describe("多空單", () => {
  const long = [p(10, 150), p(20, 170), p(20, 140)];
  const short = [p(10, 150), p(20, 130), p(20, 160)];
  const drag = (tool: DrawingTool, points: DisplayPoint[], key: string, to: DisplayPoint) => dragHandle(tool, points, key, to, f, 0.5);

  it("四個把手各自移動", () => {
    expect(drag("long_position", long, "target", p(50, 180))).toEqual([long[0], p(20, 180), long[2]]);
    expect(drag("long_position", long, "stop", p(50, 145))).toEqual([long[0], long[1], p(20, 145)]);
    expect(drag("long_position", long, "entry", p(12, 155))).toEqual([p(12, 155), long[1], long[2]]);
    expect(drag("long_position", long, "right", p(40, 0))).toEqual([long[0], p(40, 170), p(40, 140)]);
  });

  it("互不越過，至少留一檔", () => {
    expect(drag("long_position", long, "target", p(20, 120))[1]?.value).toBe(150.5);
    expect(drag("long_position", long, "stop", p(20, 200))[2]?.value).toBe(149.5);
    expect(drag("long_position", long, "entry", p(99, 200))[0]).toEqual(p(19, 169.5));
    expect(drag("long_position", long, "right", p(0, 0))[1]?.dataIndex).toBe(11);
    expect(drag("short_position", short, "target", p(20, 180))[1]?.value).toBe(149.5);
    expect(drag("short_position", short, "stop", p(20, 100))[2]?.value).toBe(150.5);
    expect(drag("short_position", short, "entry", p(10, 100))[0]?.value).toBe(130.5);
  });

  it("預設：停利為停損的兩倍、寬度約可見根數的 1/5，做空相反", () => {
    const [entry, target, stop] = defaultPosition("long_position", p(30, 150), bars, f, 0.5) as [DisplayPoint, DisplayPoint, DisplayPoint];
    // 平均振幅 4 元 × 1.5＝6 元，落在可見高度 100 元的 6～15% 之間
    expect([entry.value, target.value, stop.value]).toEqual([150, 162, 144]);
    expect(target.dataIndex).toBe(50);
    expect(stop.dataIndex).toBe(50);
    expect(defaultPosition("short_position", p(30, 150), bars, f, 0.5).map((x) => x.value)).toEqual([150, 138, 156]);
  });

  it("低價股做空的停利不會到 0 以下", () => {
    const low = defaultPosition("short_position", p(30, 1), bars, f, 0.01);
    expect(low[1]?.value).toBe(0.01);
  });
});
