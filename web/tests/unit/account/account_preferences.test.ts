import { describe, expect, it, vi } from "vitest";

import { adoptLegacy, preferenceKey, rememberedUser, rememberUser, type AuthUser } from "../../../src/data";
import { fakePreferences, memoryJson } from "./fake_preferences";

describe("跟著帳號的偏好", () => {
  it("以伺服器的為準；伺服器沒有時把本機的送上去", async () => {
    const store = memoryJson({
      [preferenceKey("theme", "u")]: { value: "dark", unsent: false },
      [preferenceKey("recent_symbols", "u")]: { value: ["2317"], unsent: false },
    });
    const { preferences, server } = fakePreferences({ store, server: new Map([["theme", "light"]]) });
    await preferences.load();
    expect(preferences.read("theme")).toBe("light");
    expect(preferences.read("first_run")).toBeNull();
    await vi.waitFor(() => expect(server.get("recent_symbols")).toEqual(["2317"]));
  });

  it("連續改動合併送出；另一台裝置下次開啟就看得到", async () => {
    const { preferences, server, state } = fakePreferences({ debounceMs: 5 });
    for (const list of [["2330"], ["2317", "2330"]]) preferences.write("recent_symbols", list);
    expect(preferences.read("recent_symbols")).toEqual(["2317", "2330"]);
    await vi.waitFor(() => expect(state.puts).toEqual([["recent_symbols", ["2317", "2330"]]]));
    const other = fakePreferences({ server });
    await other.preferences.load();
    expect(other.preferences.read("recent_symbols")).toEqual(["2317", "2330"]);
  });

  it("離線時照常讀寫；沒送出的不會被伺服器的舊值蓋掉，恢復後補送", async () => {
    const store = memoryJson();
    const server = new Map<string, unknown>([["theme", "light"]]);
    const first = fakePreferences({ store, server });
    first.state.offline = true;
    await first.preferences.load();
    first.preferences.write("theme", "dark");
    await first.preferences.flush();
    expect(first.preferences.read("theme")).toBe("dark");
    expect(server.get("theme")).toBe("light");

    const reopened = fakePreferences({ store, server });
    await reopened.preferences.load();
    expect(reopened.preferences.read("theme")).toBe("dark");
    await vi.waitFor(() => expect(server.get("theme")).toBe("dark"));
  });

  it("送出途中又改：最後一次的也會送到", async () => {
    const { preferences, server, state } = fakePreferences();
    preferences.write("theme", "dark");
    const sending = preferences.flush();
    preferences.write("theme", "light");
    await sending;
    await preferences.flush();
    expect(server.get("theme")).toBe("light");
    expect(state.puts.at(-1)).toEqual(["theme", "light"]);
  });

  it("localStorage 不能用時留在記憶體；同一瀏覽器的兩個人互不影響", async () => {
    const broken = { read: () => null, write: () => {} };
    const { preferences } = fakePreferences({ store: broken });
    preferences.write("theme", "dark");
    expect(preferences.read("theme")).toBe("dark");

    const store = memoryJson();
    fakePreferences({ store, userId: "甲" }).preferences.write("theme", "dark");
    expect(fakePreferences({ store, userId: "乙" }).preferences.read("theme")).toBeNull();
  });
});

describe("加入帳號之前的設定", () => {
  const legacy = () => ({
    "kstock.session": { symbol: "2317", layoutId: "x", theme: "dark" },
    "kstock.pending-layout": { id: "x", changes: {}, at: "2026-12-25T00:00:00Z" },
    "kstock.drawing": { favorites: ["ray"] },
    "kstock.first-run": "done",
    "kstock.indicator-favorites": ["sma"],
    "kstock.indicator-templates": [],
    "kstock.recents": ["2317"],
    "kstock.watchlist": { sort: null },
  });

  it("第一個登入的人接手並送上伺服器，舊鍵移除，第二個人拿不到", async () => {
    const store = memoryJson(legacy());
    adoptLegacy(store, "甲");
    const { preferences, server } = fakePreferences({ store, userId: "甲" });
    await preferences.load();
    await vi.waitFor(() => expect(server.size).toBe(7));
    expect(Object.fromEntries(server)).toMatchObject({ theme: "dark", first_run: "done", recent_symbols: ["2317"], drawing_defaults: { favorites: ["ray"] } });
    expect(store.read("kstock.session:甲")).toEqual({ symbol: "2317", layoutId: "x" });
    expect(store.read("kstock.pending-layout:甲")).toMatchObject({ id: "x" });
    expect(Object.keys(legacy()).filter((key) => store.map.has(key))).toEqual([]);

    adoptLegacy(store, "乙");
    expect(fakePreferences({ store, userId: "乙" }).preferences.read("recent_symbols")).toBeNull();
  });

  it("伺服器或本機已經有自己的，不被舊設定蓋掉", async () => {
    const store = memoryJson({ ...legacy(), "kstock.session:甲": { symbol: "2330" } });
    adoptLegacy(store, "甲");
    const { preferences } = fakePreferences({ store, userId: "甲", server: new Map([["theme", "light"]]) });
    await preferences.load();
    expect(preferences.read("theme")).toBe("light");
    expect(store.read("kstock.session:甲")).toEqual({ symbol: "2330" });
  });
});

describe("記住目前是誰登入", () => {
  it("存、讀、清除；壞掉的內容當作沒有", () => {
    const store = memoryJson();
    const user: AuthUser = { user_id: "u", username: "owner", role: "admin" };
    rememberUser(store, user);
    expect(rememberedUser(store)).toEqual(user);
    rememberUser(store, null);
    expect(rememberedUser(store)).toBeNull();
    for (const bad of ["x", 3, { user_id: "u" }, { ...user, role: "root" }]) {
      expect(rememberedUser(memoryJson({ "kstock.account": bad }))).toBeNull();
    }
  });
});
