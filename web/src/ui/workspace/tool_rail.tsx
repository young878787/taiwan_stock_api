/** 繪圖工具列。窄螢幕只看不畫，整條隱藏。 */
import { TOOLS } from "../format/labels";
import type { Services } from "../services";

export function ToolRail({ services }: { services: Services }) {
  const { chart } = services;
  const ready = chart.load.value.kind === "ready" && chart.port.value !== null;
  const active = chart.tool.value;
  return (
    <div class="tool-rail" role="toolbar" aria-label="繪圖工具" aria-orientation="vertical">
      {TOOLS.map(([tool, name, short]) => (
        <button
          key={tool}
          type="button"
          aria-label={name}
          title={name}
          aria-pressed={active === tool}
          disabled={!ready}
          onClick={() => chart.toggleTool(tool)}
        >
          {short}
        </button>
      ))}
      <button
        type="button"
        class="danger"
        aria-label="刪除選取的線條"
        title="刪除選取的線條（Delete）"
        disabled={!ready || chart.selected.value === null}
        onClick={() => chart.removeSelected()}
      >
        刪除
      </button>
    </div>
  );
}
