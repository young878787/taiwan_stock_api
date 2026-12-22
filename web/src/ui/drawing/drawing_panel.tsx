/** 線條清單與選取線條的屬性；部位規劃的試算。 */
import type { PositionSummary } from "../../chart";
import type { DrawingItem, SymbolMeta } from "../../data";
import { thousands } from "../../chart/model/drawing/position";
import { estimateNet } from "../format/cost";
import { toolName } from "../format/labels";
import type { Services } from "../services";

const amount = (value: number) => `${thousands(value)} 元`;
const price = (value: number) => String(Math.round(value * 100) / 100);
/** 台北日期（成本表依成交日查）。 */
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei" }).format(new Date());

function Position({ summary, category }: { summary: PositionSummary; category: SymbolMeta["category"] }) {
  const net = estimateNet(summary, category, today());
  return (
    <div class="position" aria-label="部位試算">
      {summary.problem && <p role="alert">{summary.problem}</p>}
      <table>
        <caption>未含成本</caption>
        <tbody>
          <tr>
            <th>進場</th>
            <td>{price(summary.entry)}</td>
          </tr>
          <tr>
            <th>目標</th>
            <td>{price(summary.target)}</td>
          </tr>
          <tr>
            <th>停損</th>
            <td>{price(summary.stop)}</td>
          </tr>
          <tr>
            <th>進場金額</th>
            <td>{amount(summary.amountTwd)}</td>
          </tr>
          <tr>
            <th>停損虧損</th>
            <td>{amount(summary.riskTwd)}</td>
          </tr>
          <tr>
            <th>目標獲利</th>
            <td>{amount(summary.rewardTwd)}</td>
          </tr>
          <tr>
            <th>風報比</th>
            <td>{summary.riskReward?.toFixed(2) ?? "—"}</td>
          </tr>
        </tbody>
      </table>
      {net && !summary.problem && (
        <table>
          <caption>含手續費、證交稅（估算）</caption>
          <tbody>
            <tr>
              <th>停損虧損</th>
              <td>{amount(net.risk)}</td>
            </tr>
            <tr>
              <th>目標獲利</th>
              <td>{amount(net.reward)}</td>
            </tr>
            <tr>
              <th>風報比</th>
              <td>{net.riskReward?.toFixed(2) ?? "—"}</td>
            </tr>
          </tbody>
        </table>
      )}
      {net && (
        <p class="muted">
          假設：手續費 {(net.commissionRate * 100).toFixed(4)}%（未折讓、每邊最低 20 元）、賣出證交稅 {(net.taxRate * 100).toFixed(2)}
          %（以今天的稅率計
          {net.pending && "；該稅率尚未完成立法，為保守假設"}）。不含滑價與融資融券費用。
        </p>
      )}
    </div>
  );
}

const describe = (item: DrawingItem): string =>
  item.tool === "text"
    ? `${item.text ?? ""}｜${item.points[0]?.time}`
    : item.points.map((p) => `${p.time} ${price(p.price_raw)}`).join(" → ");

function Detail({ services, item }: { services: Services; item: DrawingItem }) {
  const { chart } = services;
  const category = chart.shown.value?.meta.category;
  const summary = chart.summary(item.id);
  return (
    <fieldset class="drawing-detail">
      <legend>{toolName(item.tool)}</legend>
      <label>
        顏色
        <input
          type="color"
          value={item.style?.color ?? "#2962ff"}
          onChange={(e) => chart.patch(item.id, { style: { color: e.currentTarget.value } })}
        />
      </label>
      <label>
        線型
        <select
          value={item.style?.dash ?? "solid"}
          onChange={(e) => chart.patch(item.id, { style: { dash: e.currentTarget.value as "solid" | "dashed" | "dotted" } })}
        >
          <option value="solid">實線</option>
          <option value="dashed">虛線</option>
          <option value="dotted">點線</option>
        </select>
      </label>
      <label>
        <input type="checkbox" checked={item.locked ?? false} onChange={(e) => chart.patch(item.id, { locked: e.currentTarget.checked })} />
        鎖定
      </label>
      {item.tool === "text" && (
        <label>
          文字
          <input type="text" value={item.text ?? ""} maxLength={200} onChange={(e) => chart.patch(item.id, { text: e.currentTarget.value })} />
        </label>
      )}
      {summary && (
        <label>
          張數
          <input
            type="number"
            min={1}
            step={1}
            value={summary.qtyLots}
            onChange={(e) => {
              const lots = Number(e.currentTarget.value);
              if (Number.isFinite(lots) && lots > 0) chart.patch(item.id, { qtyLots: lots });
              else e.currentTarget.value = String(summary.qtyLots);
            }}
          />
        </label>
      )}
      <button type="button" class="danger" onClick={() => chart.removeSelected()}>
        刪除線條
      </button>
      {summary && category && <Position summary={summary} category={category} />}
    </fieldset>
  );
}

export function DrawingPanel({ services }: { services: Services }) {
  const { chart } = services;
  const ready = chart.load.value.kind === "ready";
  const items = ready ? chart.drawings.value : [];
  const selected = items.find((item) => item.id === chart.selected.value);
  return (
    <div class="drawings">
      {selected && <Detail services={services} item={selected} />}
      <ul class="rows" aria-label="線條清單">
        {items.map((item) => (
          <li key={item.id}>
            <button type="button" class="row-main" aria-pressed={item.id === chart.selected.value} onClick={() => chart.select(item.id)}>
              <span>{toolName(item.tool)}</span>
              <span class="muted">{describe(item)}</span>
            </button>
          </li>
        ))}
      </ul>
      {ready && items.length === 0 && <p class="muted">尚無線條。選左側工具後，在圖上點出錨點。</p>}
    </div>
  );
}
