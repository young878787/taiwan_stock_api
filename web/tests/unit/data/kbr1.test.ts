import { describe, expect, it } from "vitest";
import { decodeKbr, KbrError, MISSING_PRICE } from "../../../src/data/kbr1";
import { columnsToRows, daysToIso } from "../../../src/data/columns";
import { contractBytes, contractJson } from "./fixtures";

interface Case {
  file: string;
  valid: boolean;
  error?: string;
  n: number;
  columns: Record<string, (number | string | null)[]>;
}
const manifest = contractJson<{ cases: Case[] }>("fixtures/kbr/manifest.json");
const load = (file: string) => contractBytes(`fixtures/kbr/${file}`);

const decodeError = (input: ArrayBuffer | Uint8Array): string => {
  try {
    decodeKbr(input);
  } catch (error) {
    expect(error).toBeInstanceOf(KbrError);
    return (error as KbrError).code;
  }
  return "（沒有拋錯）";
};

describe("KBR1 黃金樣本", () => {
  for (const c of manifest.cases.filter((c) => c.valid)) {
    it(`${c.file} 逐欄逐值相同`, () => {
      const cols = decodeKbr(load(c.file));
      expect(cols.n).toBe(c.n);
      expect(cols.priceScale).toBe(100);
      const rows = columnsToRows(cols);
      expect(rows.map((r) => r.date)).toEqual(c.columns.date);
      for (const [key, field] of [
        ["open", "open"],
        ["high", "high"],
        ["low", "low"],
        ["close", "close"],
        ["volume_shares", "volume"],
        ["turnover_twd", "turnover"],
      ] as const) {
        expect(rows.map((r) => r[field])).toEqual(c.columns[key]);
      }
    });
  }

  for (const c of manifest.cases.filter((c) => !c.valid)) {
    it(`${c.file} 回報 ${c.error}`, () => {
      expect(decodeError(load(c.file))).toBe(c.error);
    });
  }

  it("保留 flags 非 0 視為 unsupported", () => {
    const buffer = load("basic_4.kbr");
    new DataView(buffer).setUint32(12, 1, true);
    expect(decodeError(buffer)).toBe("unsupported");
  });

  it("多出的位元組視為 length", () => {
    const padded = new Uint8Array(168);
    padded.set(new Uint8Array(load("basic_4.kbr")));
    expect(decodeError(padded)).toBe("length");
  });
});

describe("KBR1 零拷貝", () => {
  it("對齊的 buffer 直接建 view，不複製", () => {
    const buffer = load("nulls_3.kbr");
    const cols = decodeKbr(buffer);
    for (const view of [cols.date, cols.open, cols.close, cols.volumeShares, cols.turnoverTwd]) {
      expect(view.buffer).toBe(buffer);
    }
    expect(cols.open[0]).toBe(MISSING_PRICE);
    expect(cols.volumeShares[0]).toBeNaN();
  });

  it("未對齊的 Uint8Array 仍可解碼（此時才複製）", () => {
    const source = new Uint8Array(load("nulls_3.kbr"));
    const shifted = new Uint8Array(source.length + 3);
    shifted.set(source, 3);
    const cols = decodeKbr(shifted.subarray(3));
    expect(daysToIso(cols.date[2] ?? 0)).toBe("2016-02-29");
    expect(cols.turnoverTwd[2]).toBe(12150);
  });
});
