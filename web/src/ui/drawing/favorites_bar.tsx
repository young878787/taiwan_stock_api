/** 浮動收藏列：常用工具一鍵可用；可拖動、可關閉，位置與內容存本機。 */
import { GripVertical, X } from "lucide-preact";

import { IconButton } from "../common/icon_button";
import { toolName } from "../format/labels";
import { ToolIcon } from "../rail/tool_icons";
import type { Services } from "../services";
import { useFloating } from "./floating";
import { toolKey } from "./shortcuts";

export function FavoritesBar({ services }: { services: Services }) {
  const { chart, drawing } = services;
  const { favorites, spots } = drawing.prefs.value;
  const { ref, style, grip } = useFloating(
    spots.favorites,
    (room, own) => ({ x: (room.width - own.width) / 2, y: 40 }),
    (spot) => drawing.moveFloating("favorites", spot),
  );
  return (
    <div class="floating-bar" role="toolbar" aria-label="收藏工具" ref={ref} style={style}>
      <button type="button" class="grip" aria-label="移動收藏列" title="拖動，或用方向鍵移動" {...grip}>
        <GripVertical size={14} aria-hidden />
      </button>
      {favorites.map((tool) => {
        const key = toolKey(tool);
        return (
          <IconButton
            key={tool}
            label={toolName(tool)}
            hint={key ? `${toolName(tool)}（${key}）` : toolName(tool)}
            aria-pressed={chart.tool.value === tool}
            onClick={() => drawing.pick(tool)}
          >
            <ToolIcon tool={tool} />
          </IconButton>
        );
      })}
      <IconButton label="關閉收藏列" class="bar-close" onClick={drawing.toggleFavoritesBar}>
        <X size={14} aria-hidden />
      </IconButton>
    </div>
  );
}
