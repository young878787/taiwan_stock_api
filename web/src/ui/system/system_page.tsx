/** 系統頁：總覽；管理者另有告警、工作紀錄、日誌。 */
import type { Services } from "../services";
import { AlertsTable } from "./alerts_table";
import { JobsTable } from "./jobs_table";
import { LogsView } from "./logs_view";
import { Overview } from "./overview";

export function SystemPage({ services }: { services: Services }) {
  return (
    <div class="system">
      <Overview services={services} />
      {services.user.role === "admin" ? (
        <>
          <AlertsTable services={services} />
          <JobsTable services={services} />
          <LogsView services={services} runId={services.route.value.runId} />
        </>
      ) : (
        <p class="muted">告警明細、工作紀錄與日誌只有管理者可以查看。</p>
      )}
    </div>
  );
}
