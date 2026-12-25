/**
 * 左側繪圖工具列。上半：每組一格，點圖示用這組上次的工具，點右側箭頭展開整組；
 * 下半：磁吸、連續繪圖、全部鎖定、全部隱藏、收藏列、垃圾桶。窄螢幕只看不畫，整條隱藏。
 */
import { ChevronRight, Eye, EyeOff, Lock, LockOpen, Magnet, MousePointer2, PencilLine, Star, Trash2 } from "lucide-preact";

import type { DrawingTool } from "../../chart";
import { ICON, IconButton } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import { keyText, toolKey } from "../drawing/shortcuts";
import { TOOL_GROUPS, toolName, type ToolGroup } from "../format/labels";
import type { Services } from "../services";
import { countIndicators } from "../state/layout_edit";
import { ToolIcon } from "./tool_icons";

const ARROW = <ChevronRight size={10} strokeWidth={2.5} aria-hidden />;

const withKey = (name: string, key: string | undefined) => (key ? `${name}（${key}）` : name);

function Tool({ services, group, tool }: { services: Services; group: ToolGroup; tool: DrawingTool }) {
  const { chart, drawing } = services;
  const starred = drawing.prefs.value.favorites.includes(tool);
  const active = chart.tool.value === tool;
  return (
    <div class="tool-row" role="none">
      <MenuItem
        checked={active}
        icon={<ToolIcon tool={tool} size={18} />}
        hint={toolKey(tool)}
        onSelect={() => {
          if (!active) drawing.pick(tool, group.name);
        }}
      >
        {toolName(tool)}
      </MenuItem>
      <button
        type="button"
        role="menuitemcheckbox"
        class="star"
        aria-checked={starred}
        aria-label={`收藏 ${toolName(tool)}`}
        title={starred ? "移出收藏列" : "加入收藏列"}
        onClick={(event) => {
          // 收藏可以連著點好幾個，選單不收合
          event.stopPropagation();
          drawing.toggleFavorite(tool);
        }}
      >
        <Star size={15} strokeWidth={1.75} aria-hidden />
      </button>
    </div>
  );
}

function Group({ services, group }: { services: Services; group: ToolGroup }) {
  const { chart, drawing } = services;
  const ready = drawing.ready.value;
  const active = chart.tool.value;
  const tools = group.sections.flatMap((section) => section.tools);
  // 收藏列或快捷鍵選的工具也顯示在自己那一組
  const current = tools.find((tool) => tool === active) ?? drawing.prefs.value.chosen[group.name] ?? (tools[0] as DrawingTool);
  return (
    <div class="tool-group">
      <IconButton
        label={toolName(current)}
        hint={withKey(toolName(current), toolKey(current))}
        aria-pressed={active === current}
        disabled={!ready}
        onClick={() => drawing.pick(current, group.name)}
      >
        <ToolIcon tool={current} />
      </IconButton>
      <Popover label={`${group.name}…`} triggerClass="flyout" align="side" disabled={!ready} trigger={ARROW}>
        {group.sections.map((section) => (
          <div key={section.name} class="tool-section" role="group" aria-label={section.name}>
            <h3 aria-hidden="true">{section.name}</h3>
            {section.tools.map((tool) => (
              <Tool key={tool} services={services} group={group} tool={tool} />
            ))}
          </div>
        ))}
      </Popover>
    </div>
  );
}

/** 垃圾桶：移除線條、指標或兩者。做完在通知裡給「復原」，所以不再問一次。 */
function TrashMenu({ services }: { services: Services }) {
  const { chart, drawing, layouts, removals } = services;
  const total = chart.drawings.value.length;
  const lines = drawing.removable.value.length;
  const layout = layouts.current.value;
  const indicators = layout ? countIndicators(layout) : 0;
  const locked = drawing.lockedAll.value ? total : chart.drawings.value.filter((item) => item.locked).length;
  const { removeLocked } = drawing.prefs.value;
  return (
    <Popover label="移除線條與指標" align="side" disabled={!drawing.ready.value || total + indicators === 0} trigger={<Trash2 {...ICON} />}>
      {chart.selected.value !== null && (
        <MenuItem hint="Delete" onSelect={chart.removeSelected}>
          移除選取的線條
        </MenuItem>
      )}
      <MenuItem disabled={lines === 0} title={lines === 0 && total > 0 ? "線條都已鎖定" : undefined} onSelect={() => removals.clear({ lines: true })}>
        移除 {lines} 條線
      </MenuItem>
      <MenuItem disabled={indicators === 0} onSelect={() => removals.clear({ indicators: true })}>
        移除 {indicators} 個指標
      </MenuItem>
      <MenuItem disabled={lines === 0 || indicators === 0} onSelect={() => removals.clear({ lines: true, indicators: true })}>
        移除 {lines} 條線和 {indicators} 個指標
      </MenuItem>
      <hr />
      <button
        type="button"
        role="menuitemcheckbox"
        class="menu-item switch"
        aria-checked={removeLocked}
        onClick={(event) => {
          // 切換後要看得到上面的條數變化，選單不收合
          event.stopPropagation();
          drawing.toggleRemoveLocked();
        }}
      >
        <span>連同鎖定的線一起移除{locked > 0 && `（${locked} 條）`}</span>
        <span class="switch-track" aria-hidden="true" />
      </button>
    </Popover>
  );
}

export function ToolRail({ services }: { services: Services }) {
  const { chart, drawing } = services;
  const { magnet, continuous, favorites, favoritesClosed } = drawing.prefs.value;
  const ready = drawing.ready.value;
  const locked = drawing.lockedAll.value;
  const hidden = drawing.hiddenAll.value;
  return (
    <div class="tool-rail" role="toolbar" aria-label="繪圖工具" aria-orientation="vertical">
      <IconButton label="游標" hint="游標：選取與移動線條（Esc）" aria-pressed={ready && chart.tool.value === null} disabled={!ready} onClick={drawing.cursor}>
        <MousePointer2 {...ICON} />
      </IconButton>
      {TOOL_GROUPS.map((group) => (
        <Group key={group.name} services={services} group={group} />
      ))}
      <span class="divider" />
      <div class="tool-group">
        <IconButton
          label="磁吸"
          hint={magnet === "off" ? "磁吸：錨點吸附開高低收" : `磁吸中（${magnet === "weak" ? "弱" : "強"}）`}
          aria-pressed={magnet !== "off"}
          onClick={drawing.toggleMagnet}
        >
          <Magnet {...ICON} />
        </IconButton>
        <Popover label="磁吸強度" triggerClass="flyout" align="side" trigger={ARROW}>
          <MenuItem checked={magnet === "weak"} onSelect={() => drawing.setMagnet("weak")}>
            弱磁吸：靠近開高低收才吸附
          </MenuItem>
          <MenuItem checked={magnet === "strong"} onSelect={() => drawing.setMagnet("strong")}>
            強磁吸：一律吸附到開高低收
          </MenuItem>
          <MenuItem checked={magnet === "off"} onSelect={() => drawing.setMagnet("off")}>
            關閉
          </MenuItem>
        </Popover>
      </div>
      <IconButton label="連續繪圖" hint="連續繪圖：畫完不離開工具" aria-pressed={continuous} onClick={drawing.toggleContinuous}>
        <PencilLine {...ICON} />
      </IconButton>
      <IconButton label="全部鎖定" hint={locked ? "解除全部鎖定" : "全部鎖定：線條不能移動"} aria-pressed={locked} onClick={drawing.toggleLockedAll}>
        {locked ? <Lock {...ICON} /> : <LockOpen {...ICON} />}
      </IconButton>
      <IconButton
        label="全部隱藏"
        hint={withKey(hidden ? "顯示全部線條" : "隱藏全部線條", keyText("Ctrl+Alt+H"))}
        aria-pressed={hidden}
        onClick={drawing.toggleHiddenAll}
      >
        {hidden ? <EyeOff {...ICON} /> : <Eye {...ICON} />}
      </IconButton>
      <span class="divider" />
      <IconButton
        label="收藏列"
        hint={favorites.length === 0 ? "收藏列：先在工具選單點星號加入工具" : favoritesClosed ? "顯示收藏列" : "關閉收藏列"}
        aria-pressed={favorites.length > 0 && !favoritesClosed}
        disabled={favorites.length === 0}
        onClick={drawing.toggleFavoritesBar}
      >
        <Star {...ICON} />
      </IconButton>
      <TrashMenu services={services} />
    </div>
  );
}
