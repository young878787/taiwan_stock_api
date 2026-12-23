/** 測試共用：讀 contracts/ 的黃金樣本。 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const CONTRACTS = new URL("../../../../contracts/", import.meta.url);

export const contractPath = (path: string): string => fileURLToPath(new URL(path, CONTRACTS));

export const contractJson = <T>(path: string): T => JSON.parse(readFileSync(contractPath(path), "utf-8")) as T;

/** 讀成獨立的 ArrayBuffer（位移 0），模擬 fetch().arrayBuffer()。 */
export function contractBytes(path: string): ArrayBuffer {
  const data = readFileSync(contractPath(path));
  return new Uint8Array(data).buffer;
}
