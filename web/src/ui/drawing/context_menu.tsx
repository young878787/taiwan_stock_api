/** 圖表區的右鍵選單：線條上是線條的操作，空白處是價格與圖表的操作。 */
import { ClipboardPaste, Copy, CopyPlus, Eye, EyeOff, Lock, LockOpen, RotateCcw, Settings2, SlidersHorizontal, Trash2 } from "lucide-preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";

import type { ContextTarget } from "../../chart";
import type { DrawingItem } from "../../data";
import { ICON } from "../common/icon_button";
import { focusMenu, onMenuKeyDown } from "../common/menu_keys";
import { MenuItem } from "../common/popover";
import { toolName } from "../format/labels";
import { ToolIcon } from "../rail/tool_icons";
import type { Services } from "../services";
import { LayerItems } from "./layer_menu";
import { keyText, toolKey } from "./shortcuts";

const SMALL = { ...ICON, size: 16 } as const;

function DrawingItems({ services, item }: { services: Services; item: DrawingItem }) {
  const { drawing } = services;
  const { id, locked = false, visible = true } = item;
  return (
    <>
      <MenuItem icon={<Settings2 {...SMALL} />} onSelect={() => drawing.openSettings(id)}>
        設定…
      </MenuItem>
      <MenuItem icon={<CopyPlus {...SMALL} />} onSelect={() => drawing.duplicate(id)}>
        再製
      </MenuItem>
      <MenuItem icon={<Copy {...SMALL} />} hint={keyText("Ctrl+C")} onSelect={() => drawing.copy(id)}>
        複製
      </MenuItem>
      <MenuItem icon={locked ? <LockOpen {...SMALL} /> : <Lock {...SMALL} />} onSelect={() => drawing.edit(id, { locked: !locked })}>
        {locked ? "解除鎖定" : "鎖定"}
      </MenuItem>
      <MenuItem icon={visible ? <EyeOff {...SMALL} /> : <Eye {...SMALL} />} onSelect={() => drawing.setVisible(id, !visible)}>
        {visible ? "隱藏" : "顯示"}
      </MenuItem>
      <hr />
      <div role="group" aria-label="圖層">
        <LayerItems onMove={(move) => drawing.reorder(id, move)} />
      </div>
      <hr />
      <MenuItem danger icon={<Trash2 {...SMALL} />} hint="Delete" onSelect={() => drawing.remove(id)}>
        刪除
      </MenuItem>
    </>
  );
}

function ChartItems({ services, target, width, onIndicators }: { services: Services; target: ContextTarget; width: number; onIndicators: () => void }) {
  const { drawing } = services;
  const price = drawing.priceAt(target);
  return (
    <>
      {price !== null && (
        <>
          <MenuItem icon={<ToolIcon tool="horizontal_line" size={16} />} hint={toolKey("horizontal_line")} onSelect={() => drawing.drawHorizontalAt(target)}>
            在 {price} 畫水平線
          </MenuItem>
          <MenuItem icon={<Copy {...SMALL} />} onSelect={() => drawing.copyPrice(target)}>
            複製價格 {price}
          </MenuItem>
        </>
      )}
      <MenuItem icon={<ClipboardPaste {...SMALL} />} hint={keyText("Ctrl+V")} disabled={drawing.clipboard.value === null} onSelect={drawing.paste}>
        貼上線條
      </MenuItem>
      <hr />
      <MenuItem icon={<RotateCcw {...SMALL} />} onSelect={() => drawing.resetZoom(width)}>
        重設縮放
      </MenuItem>
      <MenuItem icon={<SlidersHorizontal {...SMALL} />} onSelect={onIndicators}>
        設定指標…
      </MenuItem>
    </>
  );
}

export function ContextMenu({ services, target, onIndicators }: { services: Services; target: ContextTarget; onIndicators: () => void }) {
  const { chart, drawing } = services;
  const menu = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const item = chart.drawings.value.find(({ id }) => id === target.drawingId);
  const close = () => {
    if (drawing.context.peek() === target) drawing.context.value = null;
  };

  useLayoutEffect(() => {
    const size = menu.current?.getBoundingClientRect();
    if (!size) return;
    setAt({
      left: Math.max(8, Math.min(target.x, window.innerWidth - size.width - 8)),
      top: Math.max(8, Math.min(target.y, window.innerHeight - size.height - 8)),
    });
  }, [target]);
  useEffect(() => {
    if (at && menu.current) focusMenu(menu.current);
  }, [at]);
  useEffect(() => {
    const onPointer = (event: PointerEvent) => {
      if (!menu.current?.contains(event.target as Node)) close();
    };
    document.addEventListener("pointerdown", onPointer, true);
    window.addEventListener("blur", close);
    return () => {
      document.removeEventListener("pointerdown", onPointer, true);
      window.removeEventListener("blur", close);
    };
  }, [target]);

  return (
    <div
      ref={menu}
      class="popover-content context-menu"
      role="menu"
      aria-label={item ? `${toolName(item.tool)}選單` : "圖表選單"}
      style={at ? { left: `${at.left}px`, top: `${at.top}px` } : { visibility: "hidden" }}
      onContextMenu={(event) => event.preventDefault()}
      onKeyDown={(event) => onMenuKeyDown(event, event.currentTarget)}
      onClick={close}
    >
      {item ? (
        <DrawingItems services={services} item={item} />
      ) : (
        <ChartItems services={services} target={target} width={menu.current?.parentElement?.clientWidth ?? 0} onIndicators={onIndicators} />
      )}
    </div>
  );
}
