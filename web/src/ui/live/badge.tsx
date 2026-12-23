/** 狀態列的盤中行情燈號，與分K 沒有資料時的說明。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "../services";
import type { LiveStatus } from "./feed";
import { clockText } from "./today";

/** 落後在此之內標「即時」，同後端 live/service.py 的 LIVE_DELAY_S。 */
const LIVE_S = 20;
const REASONS = {
  failures: "來源連續失敗，暫停後會自動重試",
  daily_limit: "已達每日請求上限，明天恢復",
  stale: "來源的行情太舊",
  starting: "還沒拿到第一份行情",
} as const;

export function liveText({ state, reason, as_of, delay_s, receivedAt }: LiveStatus, now: number): { text: string; tone: "ok" | "warn"; hint: string } | null {
  if (state === "off") return null;
  const at = as_of === null ? "" : `最近一份行情 ${clockText(as_of)}`;
  if (state === "closed") return { text: "行情已收盤", tone: "ok", hint: at || "非盤中時段" };
  if (state === "down") return { text: "行情中斷", tone: "warn", hint: [reason && REASONS[reason], at].filter(Boolean).join("；") };
  // 推送停了也要看得出來：從收到的那一刻繼續往上數
  const delay = (delay_s ?? 0) + Math.max(0, Math.floor((now - receivedAt) / 1000));
  return delay <= LIVE_S ? { text: "行情即時", tone: "ok", hint: at } : { text: `行情延遲 ${delay} 秒`, tone: "warn", hint: at };
}

export function LiveBadge({ services }: { services: Services }) {
  const status = services.live.status.value;
  const [now, setNow] = useState(Date.now);
  const ticking = status?.state === "live" || status?.state === "delayed";
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [ticking]);
  const shown = status && liveText(status, Math.max(now, status.receivedAt));
  if (!shown) return null;
  return (
    <span class={shown.tone === "warn" ? "badge warn" : undefined} title={shown.hint} data-testid="live-status">
      {shown.text}
    </span>
  );
}

/** 分K 還沒有東西可畫時蓋在圖上的說明。 */
export function IntradayNote({ services }: { services: Services }) {
  const { state, refresh } = services.chart.intraday;
  if (state.value === "idle" || state.value === "ready") return null;
  return (
    <div class="intraday-note" role="status" data-testid="intraday-note">
      {state.value === "loading" && "分K 載入中…"}
      {state.value === "empty" && "這一檔還沒有分K：來源不提供歷史，從開始收錄的那天起才會累積"}
      {state.value === "error" && (
        <>
          分K 載入失敗
          <button type="button" onClick={refresh}>
            重試
          </button>
        </>
      )}
    </div>
  );
}
