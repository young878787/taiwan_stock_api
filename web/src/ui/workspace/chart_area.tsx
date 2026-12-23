/** 圖表容器與載入骨架、錯誤遮罩。容器上的 data-* 反映目前顯示的內容。 */
import { useEffect, useRef } from "preact/hooks";

import { EventCard } from "../extras/event_card";
import { Legend } from "../legend/legend";
import { IntradayNote } from "../live/badge";
import { NavButtons } from "../nav/nav_buttons";
import { ReplayBar } from "../replay/replay_bar";
import type { Services } from "../services";
import { FirstRun } from "../shell/first_run";
import { LoadError } from "../shell/load_error";
import { Skeleton } from "../shell/skeleton";
import { useInspecting, useSummary } from "../shell/use_chart_state";

export function ChartArea({ services }: { services: Services }) {
  const { chart, layouts } = services;
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => chart.attach(container.current as HTMLDivElement, services.layoutReady), [chart, services]);

  const load = chart.load.value;
  const requested = chart.requested.value;
  const layout = layouts.current.value;
  const ready = load.kind === "ready" && chart.port.value !== null;

  return (
    <div
      class="chart-area"
      data-testid="chart-area"
      data-status={ready ? "ready" : load.kind === "error" ? "error" : "loading"}
      data-symbol={chart.shown.value?.symbol}
      data-interval={layout?.interval}
      data-adjust={layout?.adjust}
      data-scale={layout?.price_scale ?? "linear"}
      data-bars={chart.shown.value?.bars}
      data-replay={chart.replay.date.value ?? undefined}
      data-inspecting={useInspecting(services) || undefined}
    >
      <div class="chart" ref={container} role="img" aria-label={useSummary(services, ready)} />
      {ready && <Legend services={services} />}
      {ready && <IntradayNote services={services} />}
      {ready && <NavButtons services={services} />}
      {ready && <EventCard services={services} />}
      {ready && <ReplayBar services={services} />}
      {ready && <FirstRun />}
      {!ready && (load.kind === "error" ? <LoadError services={services} error={load} /> : <Skeleton symbol={requested} />)}
    </div>
  );
}
