/** 側欄「指標」：目前套用的指標總覽。排序、顯示、設定、移除；參數在設定對話框改。 */
import { Eye, EyeOff, Plus, Settings2, Trash2 } from "lucide-preact";
import { useState } from "preact/hooks";

import { catalog } from "../../indicators/catalog";
import { ICON, IconButton } from "../common/icon_button";
import { SeriesSelect } from "../extras/chips_legend";
import { CHIPS_NAMES, indicatorName } from "../format/labels";
import { moveIndicator, type Item } from "../indicators/edit";
import { openIndicators, openIndicatorSettings } from "../indicators/entry";
import type { Services } from "../services";
import { EmptyIndicators } from "../shell/empty";
import { MAX_INDICATORS, replaceIndicator } from "../state/layout_edit";

const SMALL = { ...ICON, size: 15 } as const;
const PLACES = { main: "主圖", sub: "副圖", volume: "主圖下緣" } as const;

interface RowProps {
  services: Services;
  item: Item;
  index: number;
  color: string | undefined;
  /** 拖曳中的提示線畫在哪一側。 */
  drop: "above" | "below" | null;
  onDragStart: () => void;
  onDragOver: () => void;
  onDrop: () => void;
  onDragEnd: () => void;
}

function Row({ services, item, index, color, drop, ...drag }: RowProps) {
  const { layouts } = services;
  const spec = catalog.indicators.find((s) => s.id === item.id);
  const name = indicatorName(item);
  const visible = item.visible ?? true;
  const settings = () => openIndicatorSettings(services, index);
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
        class="ind-item"
        title={`${spec?.name ?? item.id}\n點一下設定；拖曳或 Alt+↑／↓ 換順序`}
        onClick={settings}
        onKeyDown={(event) => {
          if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
          event.preventDefault();
          layouts.update(moveIndicator(item, index, index + (event.key === "ArrowUp" ? -1 : 1)));
        }}
      >
        <span class="ind-dot" style={{ background: color ?? "var(--border-strong)" }} />
        <span class="ind-item-name">{name}</span>
        <span class="muted">{spec && PLACES[spec.pane]}</span>
      </button>
      <IconButton label={`${visible ? "隱藏" : "顯示"} ${name}`} onClick={() => layouts.update(replaceIndicator(item, { ...item, visible: !visible }, index))}>
        {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
      </IconButton>
      <IconButton label={`設定 ${name}`} onClick={settings}>
        <Settings2 {...SMALL} />
      </IconButton>
      <IconButton label={`移除 ${name}`} onClick={() => services.removals.indicator(item, index, name)}>
        <Trash2 {...SMALL} />
      </IconButton>
    </li>
  );
}

/** 籌碼副圖：手機的圖例沒有按鈕，要在這裡換序列、隱藏與移除。 */
function ChipsRows({ services }: { services: Services }) {
  const { extras, layouts } = services;
  const chips = layouts.current.value?.chips ?? [];
  if (chips.length === 0) return null;
  return (
    <ul aria-label="籌碼副圖">
      {chips.map((item) => {
        const visible = item.visible ?? true;
        const name = CHIPS_NAMES[item.kind];
        return (
          <li key={item.kind} class={visible ? "" : "off"}>
            <span class="ind-item">
              <span class="ind-dot" style={{ background: "var(--border-strong)" }} />
              <span class="ind-item-name">{name}</span>
              <SeriesSelect services={services} item={item} />
            </span>
            <IconButton label={`${visible ? "隱藏" : "顯示"} ${name}`} onClick={() => extras.patchChips(item.kind, { visible: !visible })}>
              {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
            </IconButton>
            <IconButton label={`移除 ${name}`} onClick={() => services.removals.chips(item.kind, name)}>
              <Trash2 {...SMALL} />
            </IconButton>
          </li>
        );
      })}
    </ul>
  );
}

export function IndicatorPanel({ services }: { services: Services }) {
  const { layouts, chart } = services;
  const items = layouts.current.value?.indicators ?? [];
  const shown = chart.legend.value.info?.indicators ?? [];
  const [from, setFrom] = useState(-1);
  const [over, setOver] = useState(-1);
  const end = () => {
    setFrom(-1);
    setOver(-1);
  };
  return (
    <div class="ind-panel">
      <header class="panel-head">
        <h2>
          指標
          {items.length > 0 && (
            <span class="muted">
              {" "}
              {items.length}/{MAX_INDICATORS}
            </span>
          )}
        </h2>
        <button type="button" class="text-button" onClick={() => openIndicators(services)}>
          <Plus {...ICON} size={16} />
          新增指標
        </button>
      </header>
      <ul aria-label="已套用指標">
        {items.map((item, i) => (
          <Row
            key={`${i}-${item.id}`}
            services={services}
            item={item}
            index={i}
            color={Object.values(shown.find(({ index }) => index === i)?.colors ?? {})[0]}
            drop={i === over && from >= 0 && from !== over ? (from > over ? "above" : "below") : null}
            onDragStart={() => setFrom(i)}
            onDragOver={() => over !== i && setOver(i)}
            onDrop={() => {
              const moved = items[from];
              if (moved) layouts.update(moveIndicator(moved, from, i));
              end();
            }}
            onDragEnd={end}
          />
        ))}
      </ul>
      <ChipsRows services={services} />
      {items.length === 0 && <EmptyIndicators services={services} onAdd={() => openIndicators(services)} />}
    </div>
  );
}
