/** 頂欄的入口：「比較」鈕、除權息標記開關；以及籌碼副圖的清單（給指標對話框與指令面板）。 */
import { GitCompareArrows } from "lucide-preact";

import type { ChipsKind } from "../../chart";
import { ICON } from "../common/icon_button";
import { CHIPS_NAMES } from "../format/labels";
import type { Services } from "../services";
import type { StatusState } from "../state/status";

/** 開關用 `services.extras.toggleChips(kind)`；開著與否看版面的 `chips`。 */
export const CHIPS_ENTRIES: readonly { kind: ChipsKind; name: string; summary: string }[] = [
  { kind: "institutional", name: CHIPS_NAMES.institutional, summary: "外資、投信、自營商每日買賣超（張）" },
  { kind: "margin", name: CHIPS_NAMES.margin, summary: "融資餘額、融券餘額（張）與券資比" },
];

/** 比較期間不能用的座標：「線性」「對數」停用時的說明。 */
export const COMPARE_SCALE_HINT = "比較時只能用百分比座標";

/** 手機寬度放不下，由指令面板開啟（對話框 `{ kind: "compare" }`）。 */
export function CompareButton({ services }: { services: Services }) {
  const active = (services.layouts.current.value?.compare ?? []).length > 0;
  return (
    <button type="button" class="text-button desktop" title="和其他標的比較漲跌幅" aria-pressed={active} onClick={() => (services.dialog.value = { kind: "compare" })}>
      <GitCompareArrows {...ICON} />
      比較
    </button>
  );
}

/** 除權息事件表還沒入庫；狀態讀不到時不下判斷。 */
export const eventsMissing = (state: StatusState): boolean =>
  state.kind === "ok" && !state.status.tables.some(({ table, last_date }) => table === "adj_event" && last_date !== null);

/** 放在「圖型」選單的最下方。 */
export function MarksToggle({ services }: { services: Services }) {
  const on = services.layouts.current.value?.marks?.ex_dividend ?? true;
  return (
    <button type="button" role="menuitemcheckbox" aria-checked={on} class="menu-item ext-marks-toggle" onClick={() => services.extras.setMarks(!on)}>
      <span>
        顯示除權息標記
        {eventsMissing(services.status.value) && <small class="muted">除權息資料尚未入庫</small>}
      </span>
      <input type="checkbox" checked={on} tabIndex={-1} aria-hidden="true" />
    </button>
  );
}
