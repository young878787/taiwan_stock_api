/** 左側繪圖工具：每組一格，點圖示用上次選的工具，點角落的箭頭展開整組。窄螢幕只看不畫，整條隱藏。 */
import { signal } from "@preact/signals";
import { ChevronRight, Trash2 } from "lucide-preact";

import type { DrawingTool } from "../../chart";
import { ICON, IconButton } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import { TOOL_GROUPS, toolName } from "../format/labels";
import type { Services } from "../services";
import { ToolIcon } from "./tool_icons";

/** 每組上次用的工具。 */
const chosen = signal<Readonly<Record<string, DrawingTool>>>({});

export function ToolRail({ services }: { services: Services }) {
  const { chart } = services;
  const ready = chart.load.value.kind === "ready" && chart.port.value !== null;
  const active = chart.tool.value;
  return (
    <div class="tool-rail" role="toolbar" aria-label="繪圖工具" aria-orientation="vertical">
      {TOOL_GROUPS.map(({ name, tools }) => {
        const current = chosen.value[name] ?? (tools[0] as DrawingTool);
        return (
          <div key={name} class="tool-group">
            <IconButton label={toolName(current)} aria-pressed={active === current} disabled={!ready} onClick={() => chart.toggleTool(current)}>
              <ToolIcon tool={current} />
            </IconButton>
            {tools.length > 1 && (
              <Popover label={`${name}…`} triggerClass="flyout" align="side" disabled={!ready} trigger={<ChevronRight size={10} strokeWidth={2.5} aria-hidden />}>
                {tools.map((tool) => (
                  <MenuItem
                    key={tool}
                    checked={active === tool}
                    icon={<ToolIcon tool={tool} size={18} />}
                    onSelect={() => {
                      chosen.value = { ...chosen.value, [name]: tool };
                      if (active !== tool) chart.toggleTool(tool);
                    }}
                  >
                    {toolName(tool)}
                  </MenuItem>
                ))}
              </Popover>
            )}
          </div>
        );
      })}
      <span class="divider" />
      <IconButton
        label="刪除選取的線條"
        hint="刪除選取的線條（Delete）"
        disabled={!ready || chart.selected.value === null}
        onClick={() => chart.removeSelected()}
      >
        <Trash2 {...ICON} />
      </IconButton>
    </div>
  );
}
