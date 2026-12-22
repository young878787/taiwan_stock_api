/** 清單與分組共用的命名列；Esc 取消。 */
import { useEffect, useRef, useState } from "preact/hooks";

export function NameForm({ label, initial, onSubmit, onClose }: { label: string; initial: string; onSubmit: (name: string) => void; onClose: () => void }) {
  const [name, setName] = useState(initial);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.select(), []);
  return (
    <form
      class="name-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (name.trim() === "") return;
        onSubmit(name.trim());
        onClose();
      }}
      onKeyDown={(event) => event.key === "Escape" && onClose()}
    >
      <input ref={input} type="text" aria-label={label} maxLength={50} value={name} onInput={(e) => setName(e.currentTarget.value)} />
      <button type="submit">確定</button>
      <button type="button" onClick={onClose}>
        取消
      </button>
    </form>
  );
}
