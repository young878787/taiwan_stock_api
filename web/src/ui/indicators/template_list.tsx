/** 新增指標對話框的「樣版」：套用內建與自訂樣版、把目前的指標存成樣版。 */
import { Trash2 } from "lucide-preact";
import { useState } from "preact/hooks";

import { ConfirmButton } from "../common/confirm_button";
import { ICON } from "../common/icon_button";
import { indicatorName } from "../format/labels";
import type { Item } from "./edit";
import { BUILTIN_TEMPLATES, deleteTemplate, MAX_NAME, MAX_TEMPLATES, nameProblem, saveTemplate, type Template } from "./templates";

export function TemplateRows({ templates, onApply, onDelete }: { templates: readonly Template[]; onApply: (template: Template) => void; onDelete?: (name: string) => void }) {
  return (
    <ul class="ind-rows">
      {templates.map((template) => (
        <li key={template.name}>
          <button type="button" class="ind-row" data-row onClick={() => onApply(template)}>
            <span>{template.name}</span>
            <span class="muted">{template.indicators.map(indicatorName).join("、")}</span>
          </button>
          {onDelete && (
            <ConfirmButton class="icon-button" aria-label={`刪除樣版 ${template.name}`} title="刪除樣版" confirm="確定刪除？" onConfirm={() => onDelete(template.name)}>
              <Trash2 {...ICON} size={16} />
            </ConfirmButton>
          )}
        </li>
      ))}
    </ul>
  );
}

function SaveForm({ current, custom, onSaved }: { current: readonly Item[]; custom: readonly Template[]; onSaved: (list: Template[], name: string) => void }) {
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  const name = text.trim();
  const problem = name === "" ? null : nameProblem(name);
  const exists = custom.some((template) => template.name === name);
  const full = custom.length >= MAX_TEMPLATES && !exists;
  const save = () => {
    onSaved(saveTemplate({ name, indicators: [...current] }), name);
    setText("");
    setAsking(false);
  };
  return (
    <form
      class="ind-save"
      onSubmit={(event) => {
        event.preventDefault();
        if (name === "" || problem || full || current.length === 0) return;
        if (exists) setAsking(true);
        else save();
      }}
    >
      <label>
        <span>把目前的指標存成樣版</span>
        <input
          value={text}
          maxLength={MAX_NAME}
          placeholder="樣版名稱"
          aria-invalid={problem !== null}
          onInput={(event) => {
            setText(event.currentTarget.value);
            setAsking(false);
          }}
        />
      </label>
      <button type="submit" disabled={name === "" || problem !== null || full || current.length === 0 || asking}>
        儲存
      </button>
      {problem && <p role="alert">{problem}</p>}
      {full && <p class="muted">自訂樣版最多 {MAX_TEMPLATES} 組，刪掉一組才能再存</p>}
      {current.length === 0 && <p class="muted">目前沒有指標可以存</p>}
      {asking && (
        <p role="alert" class="ind-ask">
          已有「{name}」，要覆蓋嗎？
          <button type="button" autofocus onClick={save}>
            覆蓋
          </button>
          <button type="button" onClick={() => setAsking(false)}>
            取消
          </button>
        </p>
      )}
    </form>
  );
}

interface Props {
  current: readonly Item[];
  custom: readonly Template[];
  onCustom: (list: Template[]) => void;
  onApply: (template: Template) => void;
  onNote: (text: string) => void;
}

export function TemplateList({ current, custom, onCustom, onApply, onNote }: Props) {
  return (
    <>
      <p class="muted ind-note">套用後取代目前的指標；籌碼副圖與比較不受影響。</p>
      <TemplateRows templates={BUILTIN_TEMPLATES} onApply={onApply} />
      <h3>自訂</h3>
      {custom.length === 0 && <p class="muted ind-note">還沒有自訂樣版</p>}
      <TemplateRows templates={custom} onApply={onApply} onDelete={(name) => onCustom(deleteTemplate(name))} />
      <SaveForm
        current={current}
        custom={custom}
        onSaved={(list, name) => {
          onCustom(list);
          onNote(`已儲存「${name}」`);
        }}
      />
      <p class="muted ind-note">自訂樣版存在這台裝置</p>
    </>
  );
}
