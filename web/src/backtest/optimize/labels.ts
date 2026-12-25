/** 最佳化結果的顯示文字。 */
import type { OptimizeResult, StrategyCatalog } from "../../data";
import { decimal, percent } from "../format";
import { OBJECTIVES, type Objective, type Scalar } from "./space";

type Axis = OptimizeResult["axes"][number];

/** 選項的代號 → 名稱；同一個代號在各積木的意思相同。 */
const choiceTitle = (catalog: StrategyCatalog, value: string): string =>
  catalog.blocks.flatMap((b) => b.params.flatMap((p) => p.choices ?? [])).find((c) => c.value === value)?.title ?? value;

export function showValue(catalog: StrategyCatalog, axis: Axis, value: Scalar): string {
  if (typeof value !== "number") return choiceTitle(catalog, String(value));
  const text = Number((axis.unit === "percent" ? value * 100 : value).toFixed(6)).toLocaleString("en-US");
  return axis.unit === "percent" ? `${text}%` : axis.unit ? `${text} ${axis.unit}` : text;
}

export const showParams = (catalog: StrategyCatalog, axes: readonly Axis[], params: Readonly<Record<string, Scalar>>): string =>
  axes.map((axis) => `${axis.title} ${showValue(catalog, axis, params[axis.path] as Scalar)}`).join("、");

export const objectiveTitle = (objective: Objective): string => OBJECTIVES.find((o) => o.value === objective)?.title ?? objective;

export const showObjective = (objective: Objective, value: number | null): string => (objective === "annual_return" ? percent(value, true) : decimal(value));
