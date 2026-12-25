import { describe, expect, it } from "vitest";

import type { ContextTarget } from "../../../../src/chart";
import { line, memory, setup } from "./fake_chart";

const at = (patch: Partial<ContextTarget> = {}): ContextTarget => ({ x: 10, y: 20, drawingId: null, priceRaw: 101.234, date: "2026-01-06", ...patch });
const reload = (storage: ReturnType<typeof memory>) => setup(storage.source).ui.prefs.value;

describe("工具與偏好", () => {
  it("記住每組上次的工具、收藏、磁吸、連續繪圖與浮動列位置", () => {
    const storage = memory();
    const { ui } = setup(storage.source);
    ui.pick("ray", "線條");
    ui.toggleFavorite("ray");
    ui.toggleFavorite("rectangle");
    ui.toggleFavorite("ray");
    ui.setMagnet("strong");
    ui.toggleContinuous();
    ui.moveFloating("style", { x: 30, y: 40 });
    expect(reload(storage)).toMatchObject({
      chosen: { 線條: "ray" },
      favorites: ["rectangle"],
      magnet: "strong",
      continuous: true,
      spots: { style: { x: 30, y: 40 } },
    });
  });

  it("收藏列關掉後，再加一個收藏就重新出現", () => {
    const { ui } = setup();
    ui.toggleFavorite("ray");
    ui.toggleFavoritesBar();
    expect(ui.prefs.value.favoritesClosed).toBe(true);
    ui.toggleFavorite("text");
    expect(ui.prefs.value.favoritesClosed).toBe(false);
  });

  it("磁吸開關記得上次的強弱", () => {
    const { ui, log } = setup();
    ui.setMagnet("strong");
    ui.toggleMagnet();
    ui.toggleMagnet();
    expect(log.magnet).toEqual(["off", "strong", "off", "strong"]);
  });

  it("圖表重新掛載時重新套用磁吸、連續、鎖定與隱藏", () => {
    const { ui, log, port, fake } = setup();
    ui.setMagnet("weak");
    ui.toggleLockedAll();
    ui.toggleHiddenAll();
    port.value = null;
    port.value = { ...fake };
    expect([log.magnet.at(-1), log.continuous.at(-1), log.locked.at(-1), log.hidden.at(-1)]).toEqual(["weak", false, true, true]);
    expect(log.locked).toHaveLength(3);
  });

  it("全部隱藏時選工具會先顯示線條；還沒載入好不能選", () => {
    const { ui, log, load } = setup();
    ui.toggleHiddenAll();
    ui.pick("ray");
    expect(log.hidden).toEqual([false, true, false]);
    load.value = { kind: "loading" };
    ui.pick("text");
    expect(log.started).toHaveLength(1);
  });

  it("localStorage 不能用時照常操作", () => {
    const { ui } = setup(() => {
      throw new Error("denied");
    });
    ui.toggleFavorite("ray");
    expect(ui.prefs.value.favorites).toEqual(["ray"]);
  });

  it("存檔壞掉的欄位丟掉，不會把不合契約的樣式帶到新線條", () => {
    const { source } = memory({
      "kstock.preference.drawing_defaults:u": JSON.stringify({
        value: {
          favorites: ["ray", "nope", "ray", 3],
          chosen: { 線條: "toString" },
          magnet: "huge",
          spots: { style: { x: "1", y: 2 } },
          defaults: { ray: { style: { color: "red", width: 999, dash: "dotted" }, levels: ["a"], qtyLots: -1 }, nope: {} },
        },
      }),
    });
    expect(setup(source).ui.prefs.value).toMatchObject({
      favorites: ["ray"],
      chosen: {},
      magnet: "off",
      spots: {},
      defaults: { ray: { style: { dash: "dotted" } } },
    });
    expect(Object.keys(setup(source).ui.prefs.value.defaults)).toEqual(["ray"]);
  });
});

describe("樣式", () => {
  it("改樣式即時套用，同一種工具的新線沿用，其他工具不受影響", () => {
    const { ui, log, finish, drawings } = setup();
    const item = line();
    finish(item);
    ui.edit(item.id, { style: { color: "#cf3844" } });
    ui.edit(item.id, { style: { width: 3 }, extendRight: true });
    expect(drawings.value[0]?.style).toEqual({ color: "#cf3844", width: 3 });
    ui.pick("trend_line");
    ui.pick("ray");
    expect(log.started).toEqual([
      ["trend_line", { style: { color: "#cf3844", width: 3 }, extendRight: true }],
      ["ray", undefined],
    ]);
  });

  it("鎖定與文字內容不會變成新線條的預設", () => {
    const { ui, finish } = setup();
    const item = line({ text: "a" }, "text");
    finish(item);
    ui.edit(item.id, { locked: true });
    ui.edit(item.id, { text: "b" });
    expect(ui.prefs.value.defaults).toEqual({});
  });

  it("重設樣式：清掉外觀，保留費波比例與張數", () => {
    const { ui, finish, drawings } = setup();
    const item = line({ style: { color: "#cf3844" }, params: { levels: [0, 1], extend_left: true } }, "fib_retracement");
    finish(item);
    ui.edit(item.id, { levels: [0, 0.5, 1], style: { width: 2 } });
    ui.resetStyle(item.id);
    expect(drawings.value[0]).not.toHaveProperty("style");
    expect(drawings.value[0]?.params).toEqual({ levels: [0, 0.5, 1] });
    expect(ui.prefs.value.defaults).toEqual({ fib_retracement: { levels: [0, 0.5, 1] } });
  });
});

describe("線條操作", () => {
  it("再製與複製貼上都是新的一條並選取它", () => {
    const { ui, finish, drawings, selected } = setup();
    const item = line();
    finish(item);
    ui.duplicate(item.id);
    expect(drawings.value).toHaveLength(2);
    expect(selected.value).toBe(drawings.value[1]?.id);

    expect(ui.key("copy")).toBe(true);
    ui.remove(selected.value as string);
    expect(ui.key("paste")).toBe(true); // 原本那條刪掉後仍可貼上
    expect(drawings.value).toHaveLength(2);
    expect(selected.value).toBe(drawings.value[1]?.id);
  });

  it("沒有選取或沒有複製過時，Ctrl+C／V 交還給瀏覽器", () => {
    const { ui } = setup();
    expect(ui.key("copy")).toBe(false);
    expect(ui.key("paste")).toBe(false);
    expect(ui.key("escape")).toBe(false);
  });

  it("貼不上時說明原因", () => {
    const { ui, finish, log, fake } = setup();
    finish(line());
    fake.insertCopy = () => null;
    ui.duplicate(ui.selectedItem.value?.id ?? "");
    expect(log.notices).toEqual(["無法貼上這條線"]);
  });

  it("隱藏後取消選取；圖層順序交給圖表", () => {
    const { ui, finish, selected, drawings, log } = setup();
    const item = line();
    finish(item);
    ui.reorder(item.id, "front");
    ui.setVisible(item.id, false);
    expect(drawings.value[0]?.visible).toBe(false);
    expect(selected.value).toBeNull();
    expect(log.moves).toEqual([[item.id, "front"]]);
  });

  it("全部刪除是一步，可以一次復原", () => {
    const { ui, drawings, log } = setup();
    drawings.value = [line(), line(), line()];
    ui.removeAll();
    expect(drawings.value).toEqual([]);
    expect(log.changes).toBe(1);
  });

  it("全部刪除預設留下鎖定的線；開關打開才一起刪，並記住開關", () => {
    const storage = memory();
    const { ui, drawings, log } = setup(storage.source);
    const kept = line({ locked: true });
    drawings.value = [line(), kept];
    expect(ui.removable.value).toHaveLength(1);
    ui.removeAll();
    expect(drawings.value).toEqual([kept]);
    ui.removeAll();
    expect(log.changes).toBe(1); // 沒有可刪的就不產生復原步驟
    ui.toggleRemoveLocked();
    expect(reload(storage).removeLocked).toBe(true);
    ui.removeAll();
    expect(drawings.value).toEqual([]);
  });

  it("「全部鎖定」時每一條都算鎖定；還沒載入好不刪", () => {
    const { ui, drawings, load } = setup();
    drawings.value = [line()];
    ui.toggleLockedAll();
    expect(ui.removable.value).toEqual([]);
    ui.toggleLockedAll();
    load.value = { kind: "loading" };
    ui.removeAll();
    expect(drawings.value).toHaveLength(1);
  });

  it("改座標只動那一條，並更新修改時間", () => {
    const { ui, drawings } = setup();
    const [a, b] = [line(), line()];
    drawings.value = [a, b];
    ui.setPoints(a.id, [{ time: "2026-02-02", price_raw: 5 }, ...a.points.slice(1)]);
    expect(drawings.value[0]?.points[0]).toEqual({ time: "2026-02-02", price_raw: 5 });
    expect(drawings.value[0]?.updated_at).toBeDefined();
    expect(drawings.value[1]).toBe(b);
  });
});

describe("設定面板與編輯", () => {
  it("放好文字直接進入編輯；其他工具不會", () => {
    const { ui, finish } = setup();
    ui.pick("trend_line");
    finish(line());
    expect(ui.settings.value).toBeNull();
    ui.pick("text");
    finish(line({ text: "文字" }, "text"));
    expect(ui.settings.value).toBe("content");
  });

  it("別的裝置加的文字、貼上的文字不會跳出編輯", () => {
    const { ui, drawings, finish } = setup();
    ui.pick("text");
    finish(line({ text: "文字" }, "text"));
    ui.closeSettings();
    drawings.value = [...drawings.value, line({ text: "遠端" }, "text")];
    ui.key("copy");
    ui.key("paste");
    expect(ui.settings.value).toBeNull();
  });

  it("雙擊：文字與部位先看內容，其他先看樣式；取消選取就關閉", () => {
    const { ui, drawings, activate, selected } = setup();
    const [a, b] = [line(), line({}, "long_position")];
    drawings.value = [a, b];
    activate(b.id);
    expect([selected.value, ui.settings.value]).toEqual([b.id, "content"]);
    activate(a.id);
    expect(ui.settings.value).toBe("style");
    selected.value = null;
    expect(ui.settings.value).toBeNull();
  });
});

describe("右鍵選單", () => {
  it("點在線條上先選取它；Esc 先關選單、再關設定", () => {
    const { ui, drawings, menu, selected } = setup();
    const item = line();
    drawings.value = [item];
    ui.openSettings(item.id);
    menu(at({ drawingId: item.id }));
    expect(selected.value).toBe(item.id);
    expect(ui.escape()).toBe(true);
    expect([ui.context.value, ui.settings.value]).toEqual([null, "style"]);
    expect(ui.escape()).toBe(true);
    expect(ui.escape()).toBe(false);
  });

  it("在此畫水平線：價格吸附升降單位、沿用上次樣式並選取", () => {
    const { ui, drawings, finish, selected } = setup();
    const first = line({}, "horizontal_line");
    finish(first);
    ui.edit(first.id, { style: { dash: "dashed" } });
    ui.drawHorizontalAt(at());
    expect(drawings.value[1]).toMatchObject({
      tool: "horizontal_line",
      points: [{ time: "2026-01-06", price_raw: 101 }],
      style: { dash: "dashed" },
      created_mode: "raw",
    });
    expect(selected.value).toBe(drawings.value[1]?.id);
  });

  it("不在主圖上：沒有價格，不畫線也不複製", () => {
    const { ui, drawings, log } = setup();
    const target = at({ priceRaw: null, date: null });
    expect(ui.priceAt(target)).toBeNull();
    ui.drawHorizontalAt(target);
    ui.copyPrice(target);
    expect(drawings.value).toEqual([]);
    expect(log.clipboard).toEqual([]);
  });

  it("複製價格、重設縮放", async () => {
    const { ui, log } = setup();
    ui.copyPrice(at());
    await Promise.resolve();
    expect(log.clipboard).toEqual(["101"]);
    expect(log.notices).toEqual(["已複製價格 101"]);
    ui.resetZoom(1000);
    ui.resetZoom(9000);
    expect(log.since).toEqual(["d200", "d0"]);
  });
});
