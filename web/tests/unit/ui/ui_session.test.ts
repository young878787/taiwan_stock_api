import { describe, expect, it } from "vitest";

import { createSession } from "../../../src/ui/state/session";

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
    createSession(() => storage).save({ symbol: "2317" });
    createSession(() => storage).save({ layoutId: "x" });
    expect(createSession(() => storage).load()).toEqual({ symbol: "2317", layoutId: "x" });
  });

  it("私密模式（存取丟例外）與取不到 storage 都當作沒有", () => {
    for (const source of [() => broken, () => { throw new Error("denied"); }]) {
      const session = createSession(source);
      expect(session.load()).toEqual({});
      expect(() => session.save({ symbol: "2330" })).not.toThrow();
      expect(session.readPending()).toBeNull();
      expect(() => session.writePending(null)).not.toThrow();
    }
  });

  it("壞掉或不合法的內容忽略", () => {
    expect(createSession(() => memory({ "kstock.session": "{oops" })).load()).toEqual({});
    expect(createSession(() => memory({ "kstock.session": '{"symbol":"<img>","theme":"pink","layoutId":3}' })).load()).toEqual({});
  });

  it("未送出的版面改動可暫存與讀回", () => {
    const storage = memory();
    const session = createSession(() => storage);
    const pending = { id: "a", changes: { interval: "1w" }, at: "2026-12-22T00:00:00Z" };
    session.writePending(pending);
    expect(session.readPending()).toEqual(pending);
    session.writePending(null);
    expect(session.readPending()).toBeNull();
  });
});
