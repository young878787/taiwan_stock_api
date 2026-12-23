/** 選取線條時的浮動樣式列：只顯示這種工具能調的項目，改了立即套用並存檔。 */
import { ArrowLeftToLine, ArrowRightToLine, Copy, Eye, EyeOff, GripVertical, Layers, Lock, LockOpen, SeparatorHorizontal, Settings2, Trash2 } from "lucide-preact";

import type { DrawingItem, DrawingStyle } from "../../data";
import { ICON, IconButton } from "../common/icon_button";
import { Popover } from "../common/popover";
import { toolName } from "../format/labels";
import type { Services } from "../services";
import { useFloating } from "./floating";
import { LayerItems } from "./layer_menu";
import { ColorControl, DashControl, FillControl, FontSizeControl, WidthControl } from "./style_controls";
import { hasStyle, TRAITS } from "./tools";

const SMALL = { ...ICON, size: 16 } as const;

export function StyleBar({ services, item }: { services: Services; item: DrawingItem }) {
  const { drawing } = services;
  const { spots, favorites, favoritesClosed } = drawing.prefs.value;
  const { ref, style: position, grip } = useFloating(
    spots.style,
    // 讓開同在上方的收藏列
    (room, own) => ({ x: (room.width - own.width) / 2, y: favorites.length > 0 && !favoritesClosed ? 88 : 40 }),
    (spot) => drawing.moveFloating("style", spot),
  );
  const { id, style, params, locked = false, visible = true } = item;
  const traits = TRAITS[item.tool];
  const change = (next: DrawingStyle) => drawing.edit(id, { style: next });
  const control = { style, onChange: change };
  const middle = params?.middle_line ?? true;

  return (
    <div class="floating-bar" role="toolbar" aria-label={`${toolName(item.tool)}樣式`} data-testid="style-bar" ref={ref} style={position}>
      <button type="button" class="grip" aria-label="移動樣式列" title="拖動，或用方向鍵移動" {...grip}>
        <GripVertical size={14} aria-hidden />
      </button>
      {traits.color && <ColorControl {...control} kind={traits.color} />}
      {traits.fill && <FillControl {...control} kind={traits.fill} />}
      {traits.widths.length > 0 && <WidthControl {...control} traits={traits} />}
      {traits.dash && <DashControl {...control} />}
      {traits.font && <FontSizeControl {...control} />}
      {traits.extend && (
        <>
          <IconButton label="向左延伸" aria-pressed={params?.extend_left ?? false} onClick={() => drawing.edit(id, { extendLeft: !params?.extend_left })}>
            <ArrowLeftToLine {...SMALL} />
          </IconButton>
          <IconButton label="向右延伸" aria-pressed={params?.extend_right ?? false} onClick={() => drawing.edit(id, { extendRight: !params?.extend_right })}>
            <ArrowRightToLine {...SMALL} />
          </IconButton>
        </>
      )}
      {traits.middle && (
        <IconButton label="中線" aria-pressed={middle} onClick={() => drawing.edit(id, { middleLine: !middle })}>
          <SeparatorHorizontal {...SMALL} />
        </IconButton>
      )}
      {hasStyle(traits) && <span class="divider" />}
      <IconButton
        label="設定"
        hint="設定：樣式、座標與內容"
        aria-pressed={drawing.settings.value !== null}
        onClick={() => (drawing.settings.peek() ? drawing.closeSettings() : drawing.openSettings(id))}
      >
        <Settings2 {...SMALL} />
      </IconButton>
      <IconButton label="再製" onClick={() => drawing.duplicate(id)}>
        <Copy {...SMALL} />
      </IconButton>
      <IconButton label="鎖定" hint={locked ? "解除鎖定" : "鎖定：不能移動"} aria-pressed={locked} onClick={() => drawing.edit(id, { locked: !locked })}>
        {locked ? <Lock {...SMALL} /> : <LockOpen {...SMALL} />}
      </IconButton>
      <IconButton label="隱藏" hint={visible ? "隱藏這條線" : "顯示這條線"} aria-pressed={!visible} onClick={() => drawing.setVisible(id, !visible)}>
        {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
      </IconButton>
      <Popover label="圖層順序" align="end" trigger={<Layers {...SMALL} />}>
        <LayerItems onMove={(move) => drawing.reorder(id, move)} />
      </Popover>
      <span class="divider" />
      <IconButton label="刪除" hint="刪除（Delete）" class="danger" onClick={() => drawing.remove(id)}>
        <Trash2 {...SMALL} />
      </IconButton>
    </div>
  );
}
