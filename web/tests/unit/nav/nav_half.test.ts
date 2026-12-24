/** 移半個畫面：以真正看得到的根數計算。 */
import { signal } from "@preact/signals";
import { describe, expect, it, vi } from "vitest";

import { navKey } from "../../../src/ui/nav/keys";

describe("Ctrl+←／→", () => {
  it("移動畫面上根數的一半；畫面沒有資料時至少一根", () => {
    const press = (key: string, visible: number) => {
      const port = { getRows: vi.fn(() => Array.from({ length: visible })), scrollBars: vi.fn() };
      const services = { chart: { port: signal(port), load: signal({ kind: "ready" }) }, layouts: { current: signal({}) } };
      const event = { key, ctrlKey: true, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: null };
      expect(navKey(event, services as never)).toBe(true);
      expect(port.getRows).toHaveBeenCalledWith("visible");
      return port.scrollBars.mock.lastCall;
    };
    expect(press("ArrowLeft", 116)).toEqual([-58]);
    expect(press("ArrowRight", 68)).toEqual([34]);
    expect(press("ArrowLeft", 0)).toEqual([-1]);
  });
});
