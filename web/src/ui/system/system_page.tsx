/** 系統頁：總覽、告警、工作紀錄、日誌。 */
import type { Services } from "../services";
import { AlertsTable } from "./alerts_table";
import { JobsTable } from "./jobs_table";
import { LogsView } from "./logs_view";
import { Overview } from "./overview";

export function SystemPage({ services }: { services: Services }) {
  return (
    <div class="system">
      <Overview services={services} />
      <AlertsTable services={services} />
      <JobsTable services={services} />
      <LogsView services={services} runId={services.route.value.runId} />
    </div>
  );
}
