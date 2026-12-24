/** 狀態列：燈號、資料日期、暫值量、通知。燈號判定在後端，這裡只呈現。 */
import type { SyncStatus } from "../../chart";
import { keyText } from "../drawing/shortcuts";
import { LIGHTS, reasonText, toolName } from "../format/labels";
import { LiveBadge } from "../live/badge";
import type { Services } from "../services";

const syncText = ({ kind, pending }: SyncStatus): string =>
  kind === "saved" ? "線條已儲存" : kind === "saving" ? "線條儲存中" : `離線，待送 ${pending} 筆`;

function Conflict({ services }: { services: Services }) {
  const [conflict, ...rest] = services.chart.conflicts.value;
  if (!conflict) return null;
  const { symbol, mine, theirs } = conflict;
  const name = toolName((mine ?? theirs)?.tool ?? "trend_line");
  return (
    <span class="notice" role="alert">
      {symbol} 的{name}已在別處{theirs ? "修改" : "刪除"}，目前顯示別處的版本{rest.length > 0 && `（另有 ${rest.length} 條）`}
      <button type="button" onClick={() => services.chart.resolveConflict(true)}>
        用我的覆蓋
      </button>
      <button type="button" onClick={() => services.chart.resolveConflict(false)}>
        知道了
      </button>
    </span>
  );
}

export function StatusBar({ services }: { services: Services }) {
  const state = services.status.value;
  const { text, alert, undo } = services.notice.value;
  const status = state.kind === "ok" ? state.status : null;
  const daily = status?.tables.find((t) => t.table === "daily");
  const provisional = services.chart.shown.value?.meta.provisional_volume_date;
  const replaying = services.chart.replay.date.value;
  const reason = status?.reasons.find((r) => r.light === status.overall);

  return (
    <footer class="status-bar" aria-label="系統狀態">
      <a href="#/system" class="status-light" data-testid="status-light">
        {status ? (
          <span class={`light ${status.overall}`}>系統{LIGHTS[status.overall]}</span>
        ) : state.kind === "loading" ? (
          <span class="light none">讀取狀態中</span>
        ) : (
          <span class="light red">無法連線到伺服器{state.kind === "offline" && state.code > 0 ? `（HTTP ${state.code}）` : ""}</span>
        )}
      </a>
      {replaying ? (
        <span class="badge warn" data-testid="replay-status">
          重播至 {replaying}（之後的資料已隱藏）
        </span>
      ) : (
        daily && <span>資料至 {daily.last_date ?? "—"}</span>
      )}
      {!replaying && <LiveBadge services={services} />}
      <span class={`sync ${services.chart.sync.value.kind}`} data-testid="sync-status">
        {replaying && services.chart.sync.value.kind === "saved" ? "重播中畫的線不存檔" : syncText(services.chart.sync.value)}
      </span>
      {provisional && !replaying && <span class="badge warn">成交量為暫值（{provisional}）</span>}
      {reason && !replaying && (
        <span class="reason" title={status?.reasons.map((r) => r.detail).join("\n")}>
          {reasonText(reason)}
          {status && status.reasons.length > 1 && ` 等 ${status.reasons.length} 項`}
        </span>
      )}
      <Conflict services={services} />
      {/* 朗讀區要先在畫面上，內容換了才會念；錯誤則是出現就念 */}
      <span class={undo ? "notice toast" : "notice"} role="status">
        {!alert && text}
        {undo && (
          <button type="button" title={keyText("Ctrl+Z")} onClick={() => services.undoNotice()}>
            復原
          </button>
        )}
      </span>
      {alert && text && (
        <span class="notice" role="alert">
          {text}
        </span>
      )}
    </footer>
  );
}
