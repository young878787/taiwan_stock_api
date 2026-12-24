/** 跳到日期：單日置中，或把一段區間剛好放進畫面。 */
import { useState } from "preact/hooks";

import { dayOf } from "../../chart/model/intraday";
import { Dialog } from "../common/dialog";
import { Segmented } from "../common/segmented";
import type { Services } from "../services";
import { dateNotice, rangeNotice, rangeProblem, type GotoContext } from "./goto";

const PAGES = [
  ["date", "日期"],
  ["range", "區間"],
] as const;

/** 送出後焦點回到圖表：方向鍵可以接著平移。 */
const focusChart = () => document.querySelector<HTMLElement>(".chart-area .chart [tabindex]")?.focus({ preventScroll: true });

function DateField(props: { label: string; value: string; onInput: (value: string) => void; autofocus?: boolean; invalid?: boolean }) {
  return (
    <label class="nav-field">
      <span>{props.label}</span>
      <input
        type="date"
        // 不設上限時年份可以打到六位數
        max="9999-12-31"
        required
        autofocus={props.autofocus}
        aria-invalid={props.invalid}
        aria-describedby={props.invalid ? "nav-range-problem" : undefined}
        value={props.value}
        onInput={(event) => props.onInput(event.currentTarget.value)}
      />
    </label>
  );
}

export function GotoDialog({ services, onClose }: { services: Services; onClose: () => void }) {
  const port = services.chart.port.value;
  const [rows] = useState(() => port?.getRows("visible") ?? []);
  const last = dayOf(rows.at(-1)?.bar.date ?? "");
  const [page, setPage] = useState<"date" | "range">("date");
  const [date, setDate] = useState(last);
  const [from, setFrom] = useState(dayOf(rows[0]?.bar.date ?? ""));
  const [to, setTo] = useState(last);
  const problem = page === "range" ? rangeProblem(from, to) : "";
  const incomplete = page === "date" ? date === "" : from === "" || to === "";

  const submit = () => {
    if (!port || problem || incomplete) return;
    const context: GotoContext = {
      bars: port.getBars(),
      interval: services.layouts.current.peek()?.interval ?? "1d",
      replaying: port.getReplay() !== null,
    };
    let notice = "";
    if (page === "date") {
      const landed = port.goToDate(date);
      if (landed) notice = dateNotice(date, landed.date, context);
    } else notice = rangeNotice(from, to, port.showBetween(from, to)?.fits ?? true, context);
    if (notice) services.notify(notice);
    onClose();
    // 對話框卸下時會把焦點還給開啟它的按鈕，之後再移到圖表
    requestAnimationFrame(focusChart);
  };

  return (
    <Dialog title="跳到日期" class="nav-goto" onClose={onClose}>
      <Segmented label="方式" options={PAGES} value={page} onChange={setPage} />
      <form
        key={page}
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        {page === "date" ? (
          <DateField label="日期" value={date} onInput={setDate} autofocus />
        ) : (
          <div class="nav-range">
            <DateField label="起日" value={from} onInput={setFrom} invalid={problem !== ""} />
            <DateField label="迄日" value={to} onInput={setTo} invalid={problem !== ""} />
          </div>
        )}
        <div class="nav-submit">
          <span id="nav-range-problem" role="alert">
            {problem}
          </span>
          <button type="submit" class="nav-primary" disabled={!port || incomplete || problem !== ""}>
            {page === "date" ? "前往" : "顯示"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
