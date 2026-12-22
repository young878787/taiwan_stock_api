/** 單選按鈕組。 */
export function Segmented<V extends string>(props: {
  label: string;
  options: readonly (readonly [V, string])[];
  value: V | undefined;
  disabled?: boolean;
  onChange: (value: V) => void;
}) {
  return (
    <div class="segmented" role="group" aria-label={props.label}>
      {props.options.map(([value, text]) => (
        <button key={value} type="button" aria-pressed={props.value === value} disabled={props.disabled} onClick={() => props.onChange(value)}>
          {text}
        </button>
      ))}
    </div>
  );
}
