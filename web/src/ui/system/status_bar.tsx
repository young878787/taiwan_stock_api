/** 狀態列：燈號、資料日期、暫值量、通知。燈號判定在後端，這裡只呈現。 */
import { LIGHTS } from "../format/labels";
import type { Services } from "../services";

export function StatusBar({ services }: { services: Services }) {
  const state = services.status.value;
  const status = state.kind === "ok" ? state.status : null;
  const daily = status?.tables.find((t) => t.table === "daily");
  const provisional = services.chart.shown.value?.meta.provisional_volume_date;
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
      {daily && <span>資料至 {daily.last_date ?? "—"}</span>}
      {provisional && <span class="badge warn">成交量為暫值（{provisional}）</span>}
      {reason && (
        <span class="reason" title={status?.reasons.map((r) => r.detail).join("\n")}>
          {reason.detail}
          {status && status.reasons.length > 1 && ` 等 ${status.reasons.length} 項`}
        </span>
      )}
      {services.notice.value && (
        <span class="notice" role="status">
          {services.notice.value}
        </span>
      )}
    </footer>
  );
}
