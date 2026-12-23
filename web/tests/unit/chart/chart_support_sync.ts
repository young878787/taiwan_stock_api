/** 線條同步測試用的假伺服器：版本、衝突與重複送出的規則同後端（`kstock.userstate.drawing_ops`）。 */
import { ApiError, type DrawingItem, type DrawingOpResult, type DrawingSet, type QueuedOp } from "../../../src/data";
import type { DrawingApi } from "../../../src/chart/model/drawing/store";

export const item = (id: string, price = 100): DrawingItem => ({
  id,
  tool: "horizontal_line",
  points: [{ time: "2026-12-18", price_raw: price }],
  created_mode: "raw",
  created_at: "2026-12-22T00:00:00Z",
});
export const set = (symbol: string, ...items: DrawingItem[]): DrawingSet => ({ schema_version: 2, symbol, interval: "1d", items });
export const ids = (drawings: DrawingSet | null | undefined) => drawings?.items.map((i) => i.id);
export const priceOf = (drawings: DrawingSet | null | undefined, id: string) =>
  drawings?.items.find((i) => i.id === id)?.points[0]?.price_raw;

interface Row {
  item: DrawingItem | null;
  rev: number;
  op: string;
}

export class FakeServer {
  readonly rows = new Map<string, Map<string, Row>>();
  readonly revs = new Map<string, number>();
  /** 收到的每一批（被拒絕與中斷的也算）。 */
  readonly batches: { symbol: string; client: string; ops: { op_id: string; type: string; base_rev: number }[] }[] = [];
  gets = 0;
  /** 連不上。 */
  down = false;
  /** 套用後才斷線：客戶端收不到回應。 */
  loseResponses = 0;
  /** 拒收這些線（422）。 */
  readonly rejects = new Set<string>();
  gate: Promise<void> | null = null;

  constructor(initial: Record<string, DrawingItem[]> = {}) {
    for (const [symbol, items] of Object.entries(initial)) for (const it of items) this.write(symbol, it.id, it, "seed");
  }

  write(symbol: string, id: string, next: DrawingItem | null, op: string = crypto.randomUUID()): number {
    const rev = (this.revs.get(symbol) ?? 0) + 1;
    this.revs.set(symbol, rev);
    const rows = this.rows.get(symbol) ?? new Map<string, Row>();
    this.rows.set(symbol, rows);
    rows.set(id, { item: structuredClone(next), rev, op });
    return rev;
  }

  items(symbol: string): DrawingItem[] {
    return [...(this.rows.get(symbol)?.values() ?? [])].flatMap((row) => row.item ?? []);
  }

  readonly api: DrawingApi = {
    getDrawings: async (symbol, sinceRev) => {
      await this.gate;
      this.gets++;
      if (this.down) throw new ApiError(0, "連不上", null);
      const rows = [...(this.rows.get(symbol) ?? new Map<string, Row>())].filter(([, row]) => row.rev > (sinceRev ?? 0));
      return structuredClone({
        ...set(symbol, ...rows.flatMap(([, row]) => row.item ?? [])),
        rev: this.revs.get(symbol) ?? 0,
        ...(sinceRev !== undefined && { since_rev: sinceRev, deleted: rows.filter(([, row]) => !row.item).map(([id]) => id) }),
      });
    },
    postDrawingOps: async (symbol, { client_id, ops }) => {
      this.batches.push({ symbol, client: client_id, ops: structuredClone(ops) });
      await this.gate;
      if (this.down) throw new ApiError(0, "連不上", null);
      if (ops.some((op) => this.rejects.has((op.item?.id ?? op.id) as string))) throw new ApiError(422, "不合法", null);
      if (new Set(ops.map((op) => op.item?.id ?? op.id)).size !== ops.length) throw new ApiError(422, "同一批重複", null);
      const results = ops.map((op): DrawingOpResult => {
        const id = (op.item?.id ?? op.id) as string;
        const row = this.rows.get(symbol)?.get(id);
        if (row && row.op === op.op_id) return { op_id: op.op_id, id, status: "duplicate", rev: row.rev };
        if (row && row.rev > op.base_rev)
          return { op_id: op.op_id, id, status: "conflict", rev: row.rev, ...(row.item && { item: structuredClone(row.item) }) };
        return { op_id: op.op_id, id, status: "applied", rev: this.write(symbol, id, op.item ?? null, op.op_id) };
      });
      if (this.loseResponses > 0) {
        this.loseResponses--;
        throw new ApiError(0, "回應遺失", null);
      }
      return { symbol, rev: this.revs.get(symbol) ?? 0, results };
    },
  };
}

/** 記憶體內的待送佇列；leftovers＝上一個分頁沒送完的。 */
export function fakeOutbox(leftovers: Record<string, QueuedOp[]> = {}) {
  const saved = new Map<string, QueuedOp[]>();
  return {
    saved,
    put: async (symbol: string, ops: readonly QueuedOp[]) => void saved.set(symbol, structuredClone([...ops])),
    adopt(receive: (symbol: string, ops: QueuedOp[]) => Promise<void>) {
      for (const [symbol, ops] of Object.entries(leftovers)) void receive(symbol, structuredClone(ops));
    },
  };
}

export const gate = () => {
  let open = () => {};
  const promise = new Promise<void>((resolve) => (open = resolve));
  return { promise, open };
};
