/** 量化研究頁：qlab 產出的報告，唯讀。和網頁回測是不同的引擎與口徑，所以放在獨立的入口。 */
import { useEffect, useState } from "preact/hooks";

import { saveCsv } from "../backtest/download";
import { describeError, type ApiClient, type ResearchReport, type ResearchReportsResponse } from "../data";
import { MarkdownView } from "./MarkdownView";
import "./research.css";

export type ReportsApi = Pick<ApiClient, "listResearchReports" | "getResearchReport" | "getResearchTradesCsv">;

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
      (text) => saveCsv(file, text),
      (reason: unknown) => setError(describeError(reason)),
    );

  return (
    <div class="rs-root">
      <h2>量化研究</h2>
      <p class="rs-note">qlab 因子研究報告（唯讀）。宇宙、期間、成交時點與成本口徑以各報告內文為準，和「回測」頁不同，數字不能直接比較。</p>
      {error && <p role="alert">{error}</p>}
      {reports === null && !error && <p>載入中…</p>}
      {reports?.length === 0 && <p>尚無研究報告。</p>}
      <ul class="rs-list">
        {reports?.map((item) => (
          <li key={item.name}>
            <button type="button" aria-pressed={item.name === name} onClick={() => setName(item.name)}>
              {item.title}
            </button>
            <span class="rs-note">
              {item.name}｜更新於 {item.updated_at.slice(0, 16).replace("T", " ")}
            </span>
          </li>
        ))}
      </ul>
      {report && (
        <article aria-label={report.name}>
          {report.trades.length > 0 && (
            <p class="rs-toolbar">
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
