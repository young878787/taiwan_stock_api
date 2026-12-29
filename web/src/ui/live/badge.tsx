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
} as const;
const UPDATING = { text: "行情更新中", tone: "ok", hint: "有人看才查詢，排到這一檔後就會更新" } as const;
const PAUSED = { text: "已暫停更新，動一下就恢復", tone: "ok", hint: "30 分鐘沒有動作，暫停查詢行情" } as const;

const delayText = (seconds: number): string => (seconds < 600 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分鐘`);

/**
 * 正在看的那一檔的新鮮度。`covered` 是這一檔確認到的時刻，null＝還沒查到，省略＝伺服器沒有提供、以整個服務的時刻代替；
 * `changedAt` 是最近一次變動，沒有成交時會停住，不代表斷線。`idle`＝這一頁太久沒有動作，已停止續期。
 */
export function liveText(
  { state, reason, as_of, delay_s, receivedAt }: LiveStatus,
  now: number,
  covered?: string | null,
  changedAt?: string,
  idle = false,
): { text: string; tone: "ok" | "warn"; hint: string } | null {
  if (state === "off") return null;
  if (idle) return PAUSED;
  const at = as_of === null ? "" : `最近一份行情 ${clockText(as_of)}`;
  if (state === "closed") return { text: "行情已收盤", tone: "ok", hint: at || "非盤中時段" };
  if (state === "down") {
    if (reason === "starting") return UPDATING;
    return { text: "行情中斷", tone: "warn", hint: [reason && REASONS[reason], at].filter(Boolean).join("；") };
  }
  // 推送停了也要看得出來：從收到的那一刻繼續往上數
  const service = (delay_s ?? 0) + Math.max(0, Math.floor((now - receivedAt) / 1000));
  if (covered === null) return UPDATING;
  // 其他標的的新時間不能代表這一檔
  const behind = covered === undefined || as_of === null ? 0 : Math.max(0, Math.round((Date.parse(as_of) - Date.parse(covered)) / 1000));
  const own = covered === undefined ? at : `這一檔確認到 ${clockText(covered)}`;
  const hint = [own, changedAt && `最近變動 ${clockText(changedAt)}`].filter(Boolean).join("；");
  const delay = service + behind;
  return delay <= LIVE_S ? { text: "行情即時", tone: "ok", hint } : { text: `行情延遲 ${delayText(delay)}`, tone: "warn", hint };
}

export function LiveBadge({ services }: { services: Services }) {
  const { live, chart, route } = services;
  const status = live.status.value;
  const symbol = chart.requested.value;
  const covered = live.covered.value;
  const [now, setNow] = useState(Date.now);
  const ticking = status?.state === "live" || status?.state === "delayed";
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [ticking]);
  // 其他頁面不回報也不讀，數字沒有意義
  const shown =
    status &&
    route.value.page === "chart" &&
    liveText(
      status,
      Math.max(now, status.receivedAt),
      covered === null ? undefined : (covered.get(symbol) ?? null),
      live.quotes.value.get(symbol)?.time,
      live.idle.value,
    );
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
