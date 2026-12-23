/** 線條設定的小面板：內容（文字、比例、部位）、樣式、座標。不擋住圖表，可拖動。 */
import { Plus, X } from "lucide-preact";
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { dayOf } from "../../chart/model/intraday";
import type { DrawingItem, DrawingStyle } from "../../data";
import { IconButton } from "../common/icon_button";
import { Segmented } from "../common/segmented";
import { toolName } from "../format/labels";
import { ToolIcon } from "../rail/tool_icons";
import type { Services } from "../services";
import { useFloating } from "./floating";
import { editPoint, type PointEdit } from "./points";
import { PositionTable } from "./position_table";
import { ColorControl, DashControl, FillControl, FontSizeControl, WidthControl } from "./style_controls";
import { DEFAULT_LEVELS, hasStyle, pointNames, TAB_NAMES, TRAITS, type SettingsTab } from "./tools";

const MAX_TEXT = 500;
const MAX_LEVELS = 20;

interface Props {
  services: Services;
  item: DrawingItem;
}

const Field = ({ name, children }: { name: string; children: ComponentChildren }) => (
  <div class="field">
    <span>{name}</span>
    {children}
  </div>
);

/** 離開欄位才存：每次存檔都是一步復原。面板被關掉時也要存到。 */
function TextContent({ services, item }: Props) {
  const input = useRef<HTMLTextAreaElement>(null);
  const saved = useRef(item.text ?? "");
  saved.current = item.text ?? "";
  const { id } = item;
  useEffect(() => {
    const node = input.current;
    node?.focus();
    node?.select();
    return () => commit(node);
  }, []);
  const commit = (node: HTMLTextAreaElement | null) => {
    const text = node?.value.trimEnd() ?? "";
    if (text !== "" && text !== saved.current) {
      saved.current = text;
      services.drawing.edit(id, { text });
    }
  };
  return (
    <textarea
      ref={input}
      aria-label="文字內容"
      rows={4}
      maxLength={MAX_TEXT}
      defaultValue={item.text ?? ""}
      onBlur={(e) => commit(e.currentTarget)}
      onKeyDown={(e) => {
        if (e.isComposing) return;
        if (e.key === "Escape" || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) {
          e.stopPropagation();
          services.drawing.closeSettings();
        }
      }}
    />
  );
}

function Levels({ services, item }: Props) {
  const levels = item.params?.levels ?? [...DEFAULT_LEVELS];
  const save = (next: number[]) => services.drawing.edit(item.id, { levels: [...new Set(next)].sort((a, b) => a - b) });
  return (
    <div class="levels" role="group" aria-label="費波比例">
      {levels.map((level, i) => (
        <span key={level} class="level">
          <input
            type="number"
            step="any"
            aria-label={`比例 ${i + 1}`}
            value={level}
            onChange={(e) => {
              const value = e.currentTarget.valueAsNumber;
              if (Number.isFinite(value) && !levels.includes(value)) save(levels.with(i, value));
              else e.currentTarget.value = String(level);
            }}
          />
          <IconButton label={`移除比例 ${level}`} disabled={levels.length === 1} onClick={() => save(levels.filter((v) => v !== level))}>
            <X size={13} aria-hidden />
          </IconButton>
        </span>
      ))}
      <button
        type="button"
        class="text-button"
        disabled={levels.length >= MAX_LEVELS}
        onClick={() => save([...levels, Math.round((Math.max(...levels) + 0.1) * 1000) / 1000])}
      >
        <Plus size={14} aria-hidden />
        新增比例
      </button>
    </div>
  );
}

function PositionContent({ services, item }: Props) {
  const summary = services.chart.summary(item.id);
  const category = services.chart.shown.value?.meta.category;
  if (!summary) return null;
  return (
    <>
      <Field name="張數">
        <input
          type="number"
          aria-label="張數"
          min={1}
          step={1}
          value={summary.qtyLots}
          onChange={(e) => {
            const lots = e.currentTarget.valueAsNumber;
            if (Number.isFinite(lots) && lots > 0) services.drawing.edit(item.id, { qtyLots: lots });
            else e.currentTarget.value = String(summary.qtyLots);
          }}
        />
      </Field>
      {category && <PositionTable summary={summary} category={category} />}
    </>
  );
}

function Style({ services, item }: Props) {
  const { drawing } = services;
  const traits = TRAITS[item.tool];
  const { id, style, params, locked = false } = item;
  const control = { style, onChange: (next: DrawingStyle) => drawing.edit(id, { style: next }) };
  const check = (name: string, checked: boolean, onChange: (on: boolean) => void) => (
    <label class="check">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.currentTarget.checked)} />
      {name}
    </label>
  );
  return (
    <>
      {traits.color && (
        <Field name="顏色">
          <ColorControl {...control} kind={traits.color} />
        </Field>
      )}
      {traits.fill && (
        <Field name="填色">
          <FillControl {...control} kind={traits.fill} />
        </Field>
      )}
      {traits.widths.length > 0 && (
        <Field name="粗細">
          <WidthControl {...control} traits={traits} />
        </Field>
      )}
      {traits.dash && (
        <Field name="線型">
          <DashControl {...control} />
        </Field>
      )}
      {traits.font && (
        <Field name="字級">
          <FontSizeControl {...control} />
        </Field>
      )}
      <div class="checks">
        {traits.extend && check("向左延伸", params?.extend_left ?? false, (extendLeft) => drawing.edit(id, { extendLeft }))}
        {traits.extend && check("向右延伸", params?.extend_right ?? false, (extendRight) => drawing.edit(id, { extendRight }))}
        {traits.middle && check("中線", params?.middle_line ?? true, (middleLine) => drawing.edit(id, { middleLine }))}
        {check("鎖定位置", locked, (on) => drawing.edit(id, { locked: on }))}
      </div>
      <button type="button" class="reset" onClick={() => drawing.resetStyle(id)} title="回到預設樣式，之後新畫的也一樣">
        重設樣式
      </button>
    </>
  );
}

function Points({ services, item }: Props) {
  const { chart, drawing } = services;
  const editable = TRAITS[item.tool].points;
  if (editable === null) return <p class="muted">手繪線條不提供座標，直接在圖上拖動。</p>;
  const names = pointNames(item.tool, item.points.length);
  const position = TRAITS[item.tool].content === "position";
  const apply = (index: number, edit: PointEdit): boolean => {
    const long = chart.interval.peek() === "1w" || chart.interval.peek() === "1mo";
    const days = long ? [] : (chart.port.peek()?.getBars() ?? []).map((bar) => dayOf(bar.date));
    const rule = chart.shown.peek()?.meta.tick_rule ?? "stock";
    // 取現況而非畫面上的值：連續改兩欄時，第二次可能早於重畫
    const now = chart.drawings.peek().find(({ id }) => id === item.id) ?? item;
    const points = editPoint(item.tool, now.points, index, edit, days, rule);
    if (points) drawing.setPoints(item.id, points);
    return points !== null;
  };
  return (
    <>
      <div class="points">
        {item.points.map((point, i) => (
          <div key={i} class="point" role="group" aria-label={names[i]}>
            <span>{names[i]}</span>
            {editable !== "price" && (
              <input
                type="date"
                aria-label={`${names[i]}日期`}
                value={point.time}
                // 停損與目標共用右緣，只留一個日期欄
                disabled={position && i === 2}
                onChange={(e) => {
                  if (!apply(i, { time: e.currentTarget.value })) e.currentTarget.value = point.time;
                }}
              />
            )}
            {editable !== "date" && (
              <input
                type="number"
                step="any"
                min={0.01}
                aria-label={`${names[i]}價格`}
                value={point.price_raw}
                onChange={(e) => {
                  if (!apply(i, { price: e.currentTarget.valueAsNumber })) e.currentTarget.value = String(point.price_raw);
                }}
              />
            )}
          </div>
        ))}
      </div>
      <p class="muted">價格為原始價（未復權）；日期不是交易日時取前一個交易日。</p>
    </>
  );
}

export function SettingsPanel({ services, item, tab }: Props & { tab: SettingsTab }) {
  const { drawing } = services;
  const { content } = TRAITS[item.tool];
  // 打開時決定一次：放在線條的另一側，不擋住正在改的東西
  const [anchorX] = useState(() => services.chart.port.peek()?.getDrawingViews().find((view) => view.id === item.id)?.anchors[0]?.x ?? 0);
  const { ref, style, grip } = useFloating(
    drawing.prefs.value.spots.settings,
    (room, own) => ({ x: anchorX > room.width / 2 ? 16 : room.width - own.width - 80, y: 136 }),
    (spot) => drawing.moveFloating("settings", spot),
  );
  const tabs: [SettingsTab, string][] = [
    ...(content ? [["content", TAB_NAMES[content]] as [SettingsTab, string]] : []),
    ...(hasStyle(TRAITS[item.tool]) ? [["style", "樣式"] as [SettingsTab, string]] : []),
    ["points", "座標"],
  ];
  // 換選別的線時沿用原本的分頁；新的線沒有那一頁就用第一頁
  const shown = tabs.some(([id]) => id === tab) ? tab : (tabs[0]?.[0] ?? "points");
  return (
    <div class="settings-panel" role="dialog" aria-label={`${toolName(item.tool)}設定`} ref={ref} style={style}>
      <header tabIndex={0} aria-label="移動設定面板（方向鍵）" role="group" {...grip}>
        <ToolIcon tool={item.tool} size={18} />
        <h2>{toolName(item.tool)}</h2>
        <IconButton label="關閉設定" onClick={drawing.closeSettings}>
          <X size={16} aria-hidden />
        </IconButton>
      </header>
      <Segmented label="設定分頁" options={tabs} value={shown} onChange={(next) => drawing.openSettings(item.id, next)} />
      <div class="settings-body">
        {shown === "content" && content === "text" && <TextContent services={services} item={item} />}
        {shown === "content" && content === "levels" && <Levels services={services} item={item} />}
        {shown === "content" && content === "position" && <PositionContent services={services} item={item} />}
        {shown === "style" && <Style services={services} item={item} />}
        {shown === "points" && <Points services={services} item={item} />}
      </div>
    </div>
  );
}
