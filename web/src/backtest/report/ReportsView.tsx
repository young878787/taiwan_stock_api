/** qlab 研究報告唯讀檢視。 */
import { useEffect, useState } from "preact/hooks";

import type { ApiClient, ResearchReport, ResearchReportsResponse } from "../../data";
import { describeError } from "../job";
import { MarkdownView } from "./MarkdownView";

export type ReportsApi = Pick<ApiClient, "listResearchReports" | "getResearchReport" | "getResearchTradesCsv">;

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export function ReportsView({ api }: { api: ReportsApi }) {
  const [reports, setReports] = useState<ResearchReportsResponse["reports"] | null>(null);
  const [name, setName] = useState<string | null>(null);
  const [report, setReport] = useState<ResearchReport | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.listResearchReports(controller.signal).then(
      (response) => setReports(response.reports),
      (reason: unknown) => controller.signal.aborted || setError(describeError(reason)),
    );
    return () => controller.abort();
  }, [api]);

  useEffect(() => {
    setReport(null);
    if (name === null) return;
    const controller = new AbortController();
    setError("");
    api.getResearchReport(name, controller.signal).then(
      setReport,
      (reason: unknown) => controller.signal.aborted || setError(describeError(reason)),
    );
    return () => controller.abort();
  }, [api, name]);

  const save = (file: string) =>
    api.getResearchTradesCsv(name as string, file).then(
      (text) => download(file, text),
      (reason: unknown) => setError(describeError(reason)),
    );

  return (
    <div class="bt-reports">
      <p class="bt-note">qlab 因子研究報告（唯讀）。宇宙、期間與成本口徑以各報告內文為準，與本頁的單標的回測不同。</p>
      {error && <p role="alert">{error}</p>}
      {reports === null && !error && <p>載入中…</p>}
      {reports?.length === 0 && <p>尚無研究報告。</p>}
      <ul class="bt-report-list">
        {reports?.map((item) => (
          <li key={item.name}>
            <button type="button" aria-pressed={item.name === name} onClick={() => setName(item.name)}>
              {item.title}
            </button>
            <span class="bt-note">
              {item.name}｜更新於 {item.updated_at.slice(0, 16).replace("T", " ")}
            </span>
          </li>
        ))}
      </ul>
      {report && (
        <article aria-label={report.name}>
          {report.trades.length > 0 && (
            <p class="bt-toolbar">
              交易明細 CSV：
              {report.trades.map((file) => (
                <button key={file} type="button" onClick={() => void save(file)}>
                  下載 {file}
                </button>
              ))}
            </p>
          )}
          <MarkdownView markdown={report.markdown} />
        </article>
      )}
    </div>
  );
}
