import { describe, expect, it, vi } from "vitest";

import { createShare } from "../../../src/data";

/** 由測試決定何時完成的讀取。 */
function pending() {
  const signals: AbortSignal[] = [];
  const finish: { resolve: (value: string) => void; reject: (error: Error) => void }[] = [];
  const start = vi.fn((signal: AbortSignal) => {
    signals.push(signal);
    return new Promise<string>((resolve, reject) => finish.push({ resolve, reject }));
  });
  return { start, signals, finish };
}

describe("共用進行中的讀取", () => {
  it("同時要同一份只讀一次；完成即釋放", async () => {
    const share = createShare();
    const { start, finish } = pending();
    const both = Promise.all([share.read("a", start), share.read("a", start)]);
    expect(start).toHaveBeenCalledTimes(1);
    finish[0]?.resolve("x");
    expect(await both).toEqual(["x", "x"]);
    void share.read("a", start);
    expect(start).toHaveBeenCalledTimes(2);
    void share.read("b", start);
    expect(start).toHaveBeenCalledTimes(3);
  });

  it("失敗時大家都收到，也立即釋放", async () => {
    const share = createShare();
    const { start, finish } = pending();
    const both = [share.read("a", start), share.read("a", start)];
    finish[0]?.reject(new Error("壞了"));
    for (const one of both) await expect(one).rejects.toThrow("壞了");
    void share.read("a", start);
    expect(start).toHaveBeenCalledTimes(2);
  });

  it("取消一個不影響另一個；全部取消才中止，之後重新讀", async () => {
    const share = createShare();
    const { start, signals, finish } = pending();
    const [first, second, third] = [new AbortController(), new AbortController(), new AbortController()];
    const gone = share.read("a", start, first.signal);
    const kept = share.read("a", start, second.signal);
    first.abort();
    await expect(gone).rejects.toMatchObject({ name: "AbortError" });
    expect(signals[0]?.aborted).toBe(false);
    finish[0]?.resolve("x");
    expect(await kept).toBe("x");

    const last = share.read("a", start, third.signal);
    third.abort();
    await expect(last).rejects.toMatchObject({ name: "AbortError" });
    expect(signals[1]?.aborted).toBe(true);
    void share.read("a", start);
    expect(start).toHaveBeenCalledTimes(3);
  });

  it("換版後不加入先前的請求；先前的等待者照樣拿到結果，也不會誤刪新的", async () => {
    const share = createShare();
    const { start, finish } = pending();
    const old = share.read("a", start);
    share.renew();
    const next = share.read("a", start);
    expect(start).toHaveBeenCalledTimes(2);
    finish[0]?.resolve("舊");
    expect(await old).toBe("舊");
    const joined = share.read("a", start);
    expect(start).toHaveBeenCalledTimes(2);
    finish[1]?.resolve("新");
    expect(await Promise.all([next, joined])).toEqual(["新", "新"]);
  });
});
