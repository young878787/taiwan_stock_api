/** 週期、復權與版面。都是版面的內容，改了就自動存。 */
import type { Layout } from "../../data";
import { ADJUSTS, INTERVALS } from "../format/labels";
import type { Services } from "../services";
import { newLayout } from "../state/defaults";
import { NamedMenu } from "./named_menu";

function Segmented<V extends string>(props: {
  label: string;
  options: readonly (readonly [V, string])[];
  value: V | undefined;
  onChange: (value: V) => void;
}) {
  return (
    <div class="segmented" role="group" aria-label={props.label}>
      {props.options.map(([value, text]) => (
        <button key={value} type="button" aria-pressed={props.value === value} onClick={() => props.onChange(value)}>
          {text}
        </button>
      ))}
    </div>
  );
}

export function ChartBar({ services }: { services: Services }) {
  const { chart, layouts } = services;
  const layout = layouts.current.value;
  const patch = (changes: Partial<Layout>) =>
    layouts.update((doc) =>
      Object.entries(changes).every(([key, value]) => doc[key as keyof Layout] === value) ? doc : { ...doc, ...changes },
    );

  return (
    <>
      <Segmented label="週期" options={INTERVALS} value={layout?.interval} onChange={(interval) => patch({ interval })} />
      <Segmented label="復權" options={ADJUSTS} value={layout?.adjust} onChange={(adjust) => patch({ adjust })} />
      <NamedMenu
        kind="版面"
        items={layouts.items.value}
        selectedId={layouts.selectedId.value}
        canRemove={layouts.items.value.length > 1}
        onSelect={layouts.select}
        onCreate={(name) => layouts.create(newLayout(name, layout ?? undefined))}
        onRename={(name) => patch({ name })}
        onRemove={(id) => void layouts.remove(id)}
      />
      <div class="segmented" role="group" aria-label="線條改動">
        <button type="button" title="復原（Ctrl+Z）" disabled={chart.history.value.undo === 0} onClick={() => chart.undo()}>
          復原
        </button>
        <button type="button" title="重做（Ctrl+Shift+Z）" disabled={chart.history.value.redo === 0} onClick={() => chart.redo()}>
          重做
        </button>
      </div>
      {layouts.state.value === "offline" && <span class="badge warn">版面未載入，變更不會儲存</span>}
    </>
  );
}
