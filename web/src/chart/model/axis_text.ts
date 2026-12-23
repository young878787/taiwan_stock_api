/** 時間軸與十字線的文字：函式庫給樣板（YYYY、MM-DD、HH:mm…），內容一律由時間鍵取。 */
import { clockOf, dayOf, sessionMinute } from "./intraday";

export function axisText(key: string, template: string): string {
  const [year, month, day] = dayOf(key).split("-") as [string, string, string];
  const clock = clockOf(key);
  if (!/YYYY|MM|DD/.test(template)) {
    // 分K 每天的第一格標日期，否則看不出換日
    return clock === null || sessionMinute(key) === 0 ? `${month}-${day}` : clock;
  }
  const date = template.replace("YYYY", year).replace("MM", month).replace("DD", day);
  return clock === null ? date.replace(/\s*HH:mm(:ss)?/, "") : date.replace(/HH:mm(:ss)?/, clock);
}
