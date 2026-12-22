/** 側欄「資料」：十字線那根（移出圖表時為最後一根）的全部數值，點一列複製該值。 */
import type { Services } from "../services";
import { MISSING } from "../format/quote";
import { copyText } from "../shell/clipboard";
import { fieldsOf } from "./fields";

export function DataWindow({ services }: { services: Services }) {
  const { chart, notify } = services;
  const { info } = chart.legend.value;
  const meta = chart.shown.value?.meta;
  const ready = chart.load.value.kind === "ready";
  const adjust = services.layouts.current.value?.adjust ?? "none";
  const copy = (text: string) =>
    copyText(text).then(
      () => notify(`已複製 ${text}`),
      () => notify(`瀏覽器不允許寫入剪貼簿，內容為 ${text}`, true),
    );
  if (!ready || !info) return <p class="muted">選好標的後，這裡顯示每根 K 棒的數值</p>;
  return (
    <div class="cmd-data" data-testid="data-window">
      <header class="panel-head">
        <h2>資料</h2>
      </header>
      {fieldsOf(info, adjust, meta?.tick_rule ?? "stock").map(({ title, fields }, at) => (
        <section key={`${at}-${title}`} aria-label={title}>
          {at > 0 && <h3>{title}</h3>}
          {fields.map(({ name, text, tone, color }, i) => (
            <button key={`${i}-${name}`} type="button" class="cmd-data-row" title="點一下複製" disabled={text === MISSING} onClick={() => void copy(text)}>
              <span class="cmd-data-name">
                {color && <i style={{ background: color }} aria-hidden="true" />}
                {name}
              </span>
              <span class={`cmd-data-value ${tone ?? ""}`}>{text}</span>
            </button>
          ))}
        </section>
      ))}
    </div>
  );
}
