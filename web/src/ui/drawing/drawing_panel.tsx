/** 物件清單：由上層到下層。點選即選取；拖曳（或 Alt+↑／↓）換圖層順序。 */
import { Eye, EyeOff, Lock, LockOpen, Trash2 } from "lucide-preact";
import { useState } from "preact/hooks";

import type { DrawingItem } from "../../data";
import { ConfirmButton } from "../common/confirm_button";
import { ICON, IconButton } from "../common/icon_button";
import { toolName } from "../format/labels";
import { ToolIcon } from "../rail/tool_icons";
import type { Services } from "../services";
import { EmptyState } from "../shell/empty";
import { byLayer } from "./layers";
import { toolKey } from "./shortcuts";
import { describe } from "./tools";

const SMALL = { ...ICON, size: 15 } as const;

interface RowProps {
  services: Services;
  item: DrawingItem;
  /** 由下往上數的第幾層。 */
  layer: number;
  /** 拖曳中的提示線畫在哪一側。 */
  drop: "above" | "below" | null;
  onDragStart: () => void;
  onDragOver: () => void;
  onDrop: () => void;
  onDragEnd: () => void;
}

function Row({ services, item, layer, drop, ...drag }: RowProps) {
  const { chart, drawing } = services;
  const { id, locked = false, visible = true } = item;
  const name = toolName(item.tool);
  const summary = describe(item);
  return (
    <li
      class={`${visible ? "" : "off"} ${drop ? `drop-${drop}` : ""}`}
      draggable
      onDragStart={(event) => {
        if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
        drag.onDragStart();
      }}
      onDragOver={(event) => {
        event.preventDefault();
        drag.onDragOver();
      }}
      onDrop={(event) => {
        event.preventDefault();
        drag.onDrop();
      }}
      onDragEnd={drag.onDragEnd}
    >
      <button
        type="button"
        class="row-main"
        aria-pressed={id === chart.selected.value}
        title={`${name} ${summary}\n拖曳可換圖層順序`}
        onClick={() => chart.select(id)}
        onDblClick={() => drawing.openSettings(id)}
        onKeyDown={(event) => {
          if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
          event.preventDefault();
          const to = layer + (event.key === "ArrowUp" ? 1 : -1);
          if (to >= 0 && to < chart.drawings.peek().length) drawing.moveToLayer(id, to);
        }}
      >
        <ToolIcon tool={item.tool} size={18} />
        <span class="row-text">
          <span>{name}</span>
          <span class="muted">{summary}</span>
        </span>
      </button>
      <span class="row-actions">
        <IconButton label={`${visible ? "隱藏" : "顯示"} ${name}`} class={visible ? "" : "on"} onClick={() => drawing.setVisible(id, !visible)}>
          {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
        </IconButton>
        <IconButton label={`${locked ? "解除鎖定" : "鎖定"} ${name}`} class={locked ? "on" : ""} onClick={() => drawing.edit(id, { locked: !locked })}>
          {locked ? <Lock {...SMALL} /> : <LockOpen {...SMALL} />}
        </IconButton>
        <IconButton label={`刪除 ${name}`} onClick={() => drawing.remove(id)}>
          <Trash2 {...SMALL} />
        </IconButton>
      </span>
    </li>
  );
}

export function DrawingPanel({ services }: { services: Services }) {
  const { chart, drawing } = services;
  const ready = drawing.ready.value;
  const items = ready ? byLayer(chart.drawings.value).reverse() : [];
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const from = items.findIndex((item) => item.id === dragged);
  const to = items.findIndex((item) => item.id === over);
  const end = () => {
    setDragged(null);
    setOver(null);
  };
  const hidden = drawing.hiddenAll.value;
  const locked = drawing.lockedAll.value;
  const removable = drawing.removable.value.length;

  return (
    <div class="drawings">
      <header class="panel-head">
        <h2>物件{items.length > 0 && <span class="muted"> {items.length}</span>}</h2>
        <IconButton label={hidden ? "顯示全部" : "隱藏全部"} aria-pressed={hidden} disabled={items.length === 0 && !hidden} onClick={drawing.toggleHiddenAll}>
          {hidden ? <EyeOff {...ICON} size={16} /> : <Eye {...ICON} size={16} />}
        </IconButton>
        <IconButton label={locked ? "全部解除鎖定" : "鎖定全部"} aria-pressed={locked} disabled={items.length === 0 && !locked} onClick={drawing.toggleLockedAll}>
          {locked ? <Lock {...ICON} size={16} /> : <LockOpen {...ICON} size={16} />}
        </IconButton>
        <ConfirmButton
          class="icon-button"
          aria-label="刪除全部"
          title={items.length > 0 && removable === 0 ? "線條都已鎖定；左側垃圾桶可改為一起移除" : "刪除全部線條"}
          disabled={items.length === 0 || removable === 0}
          confirm="確定刪除？"
          onConfirm={() => services.removals.clear({ lines: true })}
        >
          <Trash2 {...ICON} size={16} />
        </ConfirmButton>
      </header>
      {hidden && items.length > 0 && <p class="hint">線條目前全部隱藏。</p>}
      <ul class="rows" aria-label="線條清單">
        {items.map((item, i) => (
          <Row
            key={item.id}
            services={services}
            item={item}
            layer={items.length - 1 - i}
            drop={i === to && from >= 0 && from !== to ? (from > to ? "above" : "below") : null}
            onDragStart={() => setDragged(item.id)}
            onDragOver={() => over !== item.id && setOver(item.id)}
            onDrop={() => {
              if (dragged && dragged !== item.id) drawing.moveToLayer(dragged, items.length - 1 - i);
              end();
            }}
            onDragEnd={end}
          />
        ))}
      </ul>
      {ready && items.length === 0 && (
        <EmptyState icon={<ToolIcon tool="trend_line" size={28} />} title="還沒有線條">
          <p class="muted desktop">按 {toolKey("trend_line")} 畫趨勢線，或選左側工具。畫好會自動儲存，其他裝置也看得到。</p>
        </EmptyState>
      )}
    </div>
  );
}
