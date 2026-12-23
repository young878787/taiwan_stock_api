/** 匯出目前畫面：圖片（下載、複製）與 CSV。重播中一律只到重播日。 */
import { dayOf, timeText } from "../../chart/model/intraday";
import type { Layout } from "../../data";
import { csvName, toCsv } from "../data_window/csv";
import { ADJUSTS, INTERVALS } from "../format/labels";
import type { ChartController } from "../workspace/controller";
import { copyImage } from "./clipboard";

interface ExporterDeps {
  chart: Pick<ChartController, "port" | "shown" | "replay">;
  layout: () => Layout | null;
  notify: (message: string, alert?: boolean) => void;
}

function download(url: string, name: string): void {
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
}

export function createExporter({ chart, layout, notify }: ExporterDeps) {
  const context = () => {
    const shown = chart.shown.peek();
    const current = layout();
    const port = chart.port.peek();
    const last = port?.getLatest()?.bar.date;
    if (!shown || !current || !port || !last) return null;
    return { shown, layout: current, port, last, adjust: ADJUSTS.find(([id]) => id === current.adjust)?.[1] ?? "" };
  };
  type Context = NonNullable<ReturnType<typeof context>>;

  const picture = async ({ shown, layout: { interval }, port, last, adjust }: Context): Promise<string> => {
    const replaying = chart.replay.date.peek();
    const name = INTERVALS.find(([id]) => id === interval)?.[1] ?? "";
    const title = `${shown.symbol} ${shown.meta.name}  ${name} K・${adjust}  ${replaying ? `重播至 ${replaying}` : `資料至 ${timeText(last)}`}`;
    const url = await port.snapshot(title);
    if (url === null) throw new Error("圖表尚未就緒");
    return url;
  };

  return {
    async saveImage(): Promise<void> {
      const now = context();
      if (!now) return;
      const replaying = chart.replay.date.peek();
      try {
        download(await picture(now), `${now.shown.symbol}_${now.layout.interval}_${replaying ? `replay_${replaying}` : dayOf(now.last)}.png`);
      } catch {
        notify("圖片產生失敗，請再試一次", true);
      }
    },
    async copyImage(): Promise<void> {
      const now = context();
      if (!now) return;
      try {
        await copyImage(picture(now));
        notify("已複製圖片");
      } catch {
        notify("無法複製，請改用下載", true);
      }
    },
    /** 口徑與畫面相同（復權、週期、可見的指標）。 */
    saveCsv(scope: "visible" | "all"): void {
      const now = context();
      const rows = now?.port.getRows(scope) ?? [];
      const [first, last] = [rows[0], rows.at(-1)];
      if (!now || !first || !last) return notify("沒有可以匯出的資料", true);
      const url = URL.createObjectURL(new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" }));
      download(
        url,
        csvName({
          symbol: now.shown.symbol,
          interval: now.layout.interval,
          adjust: now.adjust,
          from: dayOf(first.bar.date),
          to: dayOf(last.bar.date),
          replay: chart.replay.date.peek() !== null,
        }),
      );
      // 下載在下一個工作才開始讀
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    },
  };
}

export type Exporter = ReturnType<typeof createExporter>;
