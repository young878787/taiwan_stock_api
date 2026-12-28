/** 自己的歷史紀錄：釘選、改名、刪除、重新開啟；有工作在跑時自動更新。 */
import { useEffect, useRef, useState } from "preact/hooks";

import { createPolling, describeError, type ApiClient, type BacktestList, type BacktestUpdate } from "../../data";
import { count, dateTime, decimal, EMPTY, percent, tone, twd } from "../format";
import { isActive } from "../job";

export type HistoryApi = Pick<ApiClient, "listBacktests" | "updateBacktest" | "cancelBacktest" | "deleteBacktest">;
type Item = BacktestList["items"][number];

const PAGE = 50;
const STATES: Record<Item["state"], string> = { queued: "排隊中", running: "執行中", done: "完成", failed: "失敗", cancelled: "已取消" };

interface Props {
  api: HistoryApi;
  /** 分頁看得到時才更新。 */
  active: boolean;
  refreshMs: number;
  onOpen(jobId: string): void;
}

export function HistoryView({ api, active, refreshMs, onOpen }: Props) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [doomed, setDoomed] = useState<string | null>(null);
  /** 只採用最後一次讀取的結果。 */
  const latest = useRef(0);
  const shown = Math.max(PAGE, items?.length ?? 0);

  const loading = useRef(0);

  /** 回傳有沒有讀到。 */
  const load = async (limit: number): Promise<boolean> => {
    const turn = ++latest.current;
    loading.current += 1;
    try {
      const found: Item[] = [];
      let size = 0;
      do {
        const page = await api.listBacktests({ offset: found.length, limit: PAGE });
        found.push(...page.items);
        size = page.total;
        if (page.next_offset === null) break;
      } while (found.length < limit);
      if (turn !== latest.current) return true;
      setItems(found);
      setTotal(size);
      setError("");
      return true;
    } catch (reason) {
      if (turn === latest.current) setError(describeError(reason));
      return false;
    } finally {
      loading.current -= 1;
    }
  };

  const busy = items?.some((item) => isActive(item.state)) ?? false;
  useEffect(() => {
    if (active) void load(shown);
  }, [active, api]);
  useEffect(() => {
    if (!active || !busy) return;
    // 正在手動讀取時略過這一輪，不蓋掉它
    const polling = createPolling(async () => loading.current > 0 || load(shown), refreshMs);
    polling.start(false);
    return polling.stop;
  }, [active, busy, shown, refreshMs]);

  const act = async (work: () => Promise<unknown>): Promise<void> => {
    try {
      await work();
      await load(shown);
    } catch (reason) {
      setError(describeError(reason));
    }
  };
  const update = (id: string, change: BacktestUpdate) => act(() => api.updateBacktest(id, change));

  const actions = (item: Item) => (
    <div class="bt-actions">
      <button type="button" onClick={() => onOpen(item.job_id)}>
        {item.legacy ? "載入設定" : isActive(item.state) ? "看進度" : "開啟"}
      </button>
      <button type="button" aria-pressed={item.pinned} onClick={() => void update(item.job_id, { pinned: !item.pinned })}>
        {item.pinned ? "取消釘選" : "釘選"}
      </button>
      <button type="button" onClick={() => setEditing({ id: item.job_id, name: item.name })}>
        改名
      </button>
      {isActive(item.state) ? (
        <button type="button" onClick={() => void act(() => api.cancelBacktest(item.job_id))}>
          取消
        </button>
      ) : doomed === item.job_id ? (
        <button
          type="button"
          class="bt-danger"
          onBlur={() => setDoomed(null)}
          onClick={() => {
            setDoomed(null);
            void act(() => api.deleteBacktest(item.job_id));
          }}
        >
          確定刪除
        </button>
      ) : (
        <button type="button" onClick={() => setDoomed(item.job_id)}>
          刪除
        </button>
      )}
    </div>
  );

  const title = (item: Item) =>
    editing?.id === item.job_id ? (
      <form
        class="bt-toolbar"
        onSubmit={(event) => {
          event.preventDefault();
          setEditing(null);
          void update(item.job_id, { name: editing.name.trim() });
        }}
      >
        <input aria-label="名稱" maxLength={60} value={editing.name} onInput={(e) => setEditing({ ...editing, name: e.currentTarget.value })} />
        <button type="submit">儲存</button>
        <button type="button" onClick={() => setEditing(null)}>
          放棄
        </button>
      </form>
    ) : (
      <>
        {item.pinned && <span class="bt-tag">釘選</span>}
        {item.legacy && (
          <span class="bt-tag" title="第一版引擎的紀錄：不顯示結果圖，可以載入設定用新引擎重跑">
            舊版
          </span>
        )}
        {item.kind === "optimization" && <span class="bt-tag">最佳化</span>}
        <b>{item.name || item.label}</b>
        {item.name && <div class="bt-note">{item.label}</div>}
      </>
    );

  return (
    <section aria-label="歷史紀錄">
      <p class="bt-note">保存最近 200 筆；釘選的不會自動清除。最佳化顯示的是最佳組合在保留期（樣本外）的數字。</p>
      {error && <p role="alert">{error}</p>}
      {items === null && !error && <p>載入中…</p>}
      {items?.length === 0 && <p>還沒有紀錄。</p>}
      {items && items.length > 0 && (
        <div class="bt-scroll">
          <table class="bt-table bt-history">
            <thead>
              <tr>
                <th>設定</th>
                <th>狀態</th>
                <th>期間／送出時間</th>
                <th>淨損益</th>
                <th>年化</th>
                <th>Sharpe</th>
                <th>最大回撤</th>
                <th>完整交易</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.job_id}>
                  <td>{title(item)}</td>
                  <td title={item.error?.message}>
                    {STATES[item.state]}
                    {item.progress && item.progress.total > 1 && ` ${percent(item.progress.done / item.progress.total, false, 0)}`}
                    {item.summary?.trials ? `｜${count(item.summary.trials, "組")}` : ""}
                  </td>
                  <td>
                    {item.period.start} ～ {item.period.end}
                    <div class="bt-note">{dateTime(item.submitted_at)}</div>
                  </td>
                  <td class={tone(item.summary?.net_profit_twd)}>{twd(item.summary?.net_profit_twd, true)}</td>
                  <td class={tone(item.summary?.annual_return)}>{percent(item.summary?.annual_return, true)}</td>
                  <td>{decimal(item.summary?.sharpe)}</td>
                  <td>{percent(item.summary?.max_drawdown)}</td>
                  <td>{item.summary ? count(item.summary.closed_trades, "筆") : EMPTY}</td>
                  <td>{actions(item)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {items && items.length < total && (
        <button type="button" onClick={() => void load(items.length + PAGE)}>
          載入更多（{items.length}／{total}）
        </button>
      )}
    </section>
  );
}
