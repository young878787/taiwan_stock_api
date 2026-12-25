import { describe, expect, it } from "vitest";

import { createLocalJson, type StorageSource } from "../../../src/data";
import { createSession } from "../../../src/ui/state/session";

const sessionOf = (source: StorageSource, userId = "u") => createSession(userId, createLocalJson(source));

function memory(initial: Record<string, string> = {}): Pick<Storage, "getItem" | "setItem" | "removeItem"> {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}

const broken = {
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
  removeItem: () => {
    throw new Error("SecurityError");
  },
};

describe("上次狀態的指標（localStorage）", () => {
  it("存取與合併", () => {
    const storage = memory();
    sessionOf(() => storage).save({ symbol: "2317" });
    sessionOf(() => storage).save({ layoutId: "x" });
    expect(sessionOf(() => storage).load()).toEqual({ symbol: "2317", layoutId: "x" });
  });

  it("每人各自一份：換人登入看不到前一個人的標的與未送出的版面", () => {
    const storage = memory();
    const pending = { id: "a", changes: {}, at: "2026-12-25T00:00:00Z" };
    sessionOf(() => storage, "甲").save({ symbol: "2317" });
    sessionOf(() => storage, "甲").writePending(pending);
    expect(sessionOf(() => storage, "乙").load()).toEqual({});
    expect(sessionOf(() => storage, "乙").readPending()).toBeNull();
    expect(sessionOf(() => storage, "甲").readPending()).toEqual(pending);
  });

  it("私密模式（存取丟例外）與取不到 storage 都當作沒有", () => {
    for (const source of [() => broken, () => { throw new Error("denied"); }]) {
      const session = sessionOf(source);
      expect(session.load()).toEqual({});
      expect(() => session.save({ symbol: "2330" })).not.toThrow();
      expect(session.readPending()).toBeNull();
      expect(() => session.writePending(null)).not.toThrow();
    }
  });

  it("壞掉或不合法的內容忽略", () => {
    expect(sessionOf(() => memory({ "kstock.session:u": "{oops" })).load()).toEqual({});
    expect(sessionOf(() => memory({ "kstock.session:u": '{"symbol":"<img>","theme":"pink","layoutId":3}' })).load()).toEqual({});
  });

  it("未送出的版面改動可暫存與讀回", () => {
    const storage = memory();
    const session = sessionOf(() => storage);
    const pending = { id: "a", changes: { interval: "1w" }, at: "2026-12-22T00:00:00Z" };
    session.writePending(pending);
    expect(session.readPending()).toEqual(pending);
    session.writePending(null);
    expect(session.readPending()).toBeNull();
  });
});
