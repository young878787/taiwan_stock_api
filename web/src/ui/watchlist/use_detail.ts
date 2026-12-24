/** 詳情卡要另外查的資料：籌碼（隨標的）與市值（全市場一份，查一次共用）。 */
import { useEffect, useState } from "preact/hooks";

import { ApiError, type ApiClient, type MarketCapResponse } from "../../data";
import { chipsRange, type Institutional, type Margin } from "./detail";

/** 用鍵盤連續切換標的時，停下來才查。 */
const SETTLE_MS = 200;
const CAP_LIMIT = 500;

export interface Chips {
  institutional: Institutional | null;
  margin: Margin | null;
  /** loading：還沒回來；failed：至少一種查不到（連線或伺服器錯誤）。 */
  state: "loading" | "ready" | "failed";
}

const LOADING: Chips = { institutional: null, margin: null, state: "loading" };

/** last：該檔最後交易日；version：資料版本，變了就重查。 */
export function useChips(api: Pick<ApiClient, "getChips">, symbol: string, last: string, version: string, asOf: string | null): Chips {
  const { start, end } = chipsRange(last, asOf);
  const key = [symbol, start, end, version].join("|");
  const [result, setResult] = useState<{ key: string; chips: Chips }>({ key: "", chips: LOADING });

  useEffect(() => {
    const controller = new AbortController();
    const query = { start, ...(end !== undefined && { end }) };
    const load = async (): Promise<void> => {
      const [institutional, margin] = await Promise.allSettled([
        api.getChips(symbol, "institutional", query, controller.signal),
        api.getChips(symbol, "margin", query, controller.signal),
      ]);
      if (controller.signal.aborted) return;
      setResult({
        key,
        chips: {
          institutional: institutional.status === "fulfilled" ? institutional.value.columns : null,
          margin: margin.status === "fulfilled" ? margin.value.columns : null,
          state: institutional.status === "fulfilled" && margin.status === "fulfilled" ? "ready" : "failed",
        },
      });
    };
    const timer = setTimeout(() => void load(), SETTLE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, key]);

  return result.key === key ? result.chips : LOADING;
}

export function createMarketCap(api: Pick<ApiClient, "getMarketCap">) {
  const cache = new Map<string, Promise<MarketCapResponse | null>>();
  return (version: string, date: string | null): Promise<MarketCapResponse | null> => {
    const key = `${version}|${date}`;
    const hit = cache.get(key);
    if (hit) return hit;
    const request = api.getMarketCap({ limit: CAP_LIMIT, ...(date !== null && { date }) }).catch((error: unknown) => {
      // 伺服器明確說沒有快照：這個版本不必再問；連不上則下次再試
      if (!(error instanceof ApiError) || error.status === 0) cache.delete(key);
      return null;
    });
    cache.set(key, request);
    return request;
  };
}

export type MarketCapSource = ReturnType<typeof createMarketCap>;

export function useMarketCap(source: MarketCapSource, version: string, date: string | null): MarketCapResponse | null {
  const [cap, setCap] = useState<MarketCapResponse | null>(null);
  useEffect(() => {
    let live = true;
    setCap(null);
    void source(version, date).then((next) => live && setCap(next));
    return () => {
      live = false;
    };
  }, [source, version, date]);
  return cap;
}
