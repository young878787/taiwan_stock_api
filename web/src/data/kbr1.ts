/**
 * KBR1 日K 二進位格式解碼（設計文件 §6.2；樣本 contracts/fixtures/kbr/）。
 *
 * 欄式、little-endian；回傳的 TypedArray 直接指向輸入 buffer（零拷貝）。
 */
import type { BarColumns } from "./columns";

/** 價格欄缺值（INT32_MIN）；量額欄缺值為 NaN。 */
export const MISSING_PRICE = -2147483648;

const HEADER_SIZE = 16;
const PRICE_SCALE = 100;
const MAGIC = 0x3152424b; // "KBR1" 以 little-endian uint32 讀出
const HOST_IS_LITTLE_ENDIAN = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1;

/** 與 manifest.json 相同的穩定錯誤代碼。 */
export type KbrErrorCode = "magic" | "unsupported" | "length";

export class KbrError extends Error {
  override readonly name = "KbrError";

  constructor(
    readonly code: KbrErrorCode,
    message: string,
  ) {
    super(`${code}: ${message}`);
  }
}

/**
 * 解碼一個分塊。輸入是 Uint8Array 且起點未 8 bytes 對齊時會先複製一份（float64 需要對齊）；
 * fetch 與 IndexedDB 拿到的 ArrayBuffer 一定對齊，不會複製。
 */
export function decodeKbr(input: ArrayBuffer | Uint8Array): BarColumns {
  if (!HOST_IS_LITTLE_ENDIAN) throw new KbrError("unsupported", "不支援 big-endian 主機");
  let bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (bytes.byteOffset % 8 !== 0) bytes = bytes.slice();
  if (bytes.byteLength < HEADER_SIZE) throw new KbrError("length", "長度不足 16 bytes 標頭");

  const { buffer, byteOffset } = bytes;
  const header = new DataView(buffer, byteOffset, HEADER_SIZE);
  if (header.getUint32(0, true) !== MAGIC) throw new KbrError("magic", "magic 不是 KBR1");
  const n = header.getUint32(4, true);
  const scale = header.getUint32(8, true);
  const flags = header.getUint32(12, true);
  if (scale !== PRICE_SCALE || flags !== 0) {
    throw new KbrError("unsupported", `不支援的 price_scale=${scale} 或 flags=${flags}`);
  }
  const int32End = HEADER_SIZE + 20 * n;
  const floatStart = Math.ceil(int32End / 8) * 8;
  const expected = floatStart + 16 * n;
  if (bytes.byteLength !== expected) throw new KbrError("length", `長度 ${bytes.byteLength} ≠ 預期 ${expected}`);

  const int32 = (index: number) => new Int32Array(buffer, byteOffset + HEADER_SIZE + 4 * n * index, n);
  const float64 = (index: number) => new Float64Array(buffer, byteOffset + floatStart + 8 * n * index, n);
  return {
    n,
    priceScale: scale,
    date: int32(0),
    open: int32(1),
    high: int32(2),
    low: int32(3),
    close: int32(4),
    volumeShares: float64(0),
    turnoverTwd: float64(1),
  };
}
