"""線條逐條同步：雙寫入者、重送冪等、衝突、軟刪除、整組覆寫的版本檢查、使用者隔離。"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import race_behind_row_lock
from userstate_support import open_store, schema_errors

from kstock.userstate import RevisionConflict, UserStateStore

TAIPEI = ZoneInfo("Asia/Taipei")
T0 = datetime(2026, 12, 22, 9, 0, tzinfo=TAIPEI)
SYMBOL = "2330"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def state(test_settings, clock) -> UserStateStore:
    return open_store(test_settings, clock=clock)


def uid(n: int, kind: str = "0") -> str:
    return f"{kind * 8}-0000-4000-8000-{n:012d}"


def line(n: int, price: float = 100.0, **changes) -> dict:
    return {
        "id": uid(n),
        "tool": "horizontal_line",
        "points": [{"time": "2026-12-01", "price_raw": price}],
        "created_mode": "raw",
        "created_at": "2026-12-22T09:00:00+08:00",
        **changes,
    }


def put(op: int, item: dict, base: int = 0) -> dict:
    return {"op_id": uid(op, "b"), "type": "put", "item": item, "base_rev": base}


def delete(op: int, n: int, base: int) -> dict:
    return {"op_id": uid(op, "b"), "type": "delete", "id": uid(n), "base_rev": base}


def apply(state: UserStateStore, *ops: dict) -> list[dict]:
    outcome = state.apply_drawing_ops(SYMBOL, list(ops)).to_contract()
    assert schema_errors("drawing_ops_response", outcome) == []
    return outcome["results"]


def items(state: UserStateStore) -> list[dict]:
    return state.get_drawings(SYMBOL).to_contract()["items"]


def test_two_writers_keep_both_lines(state):
    """兩個分頁都從空白（rev 0）開始各畫一條：兩條都要在。"""
    [a] = apply(state, put(1, line(1)))
    [b] = apply(state, put(2, line(2)))
    assert (a["status"], a["rev"], b["status"], b["rev"]) == ("applied", 1, "applied", 2)
    assert [i["id"] for i in items(state)] == [uid(1), uid(2)]
    assert state.get_drawings(SYMBOL).rev == 2
    assert schema_errors("drawing", state.get_drawings(SYMBOL).to_contract()) == []


def test_concurrent_writers_lose_nothing(state):
    errors: list[Exception] = []

    def write(start: int) -> None:
        try:
            for n in range(start, start + 20):
                apply(state, put(n, line(n)))
        except Exception as exc:  # noqa: BLE001 （帶回主執行緒斷言）
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(start,)) for start in (100, 200, 300)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(items(state)) == 60 and state.get_drawings(SYMBOL).rev == 60


def test_simultaneous_edits_of_one_line_conflict_instead_of_overwriting(state, test_settings):
    """兩個分頁同時以第 1 版為基礎改同一條線：只能有一個成功，另一個要收到衝突。"""
    apply(state, put(1, line(1, 100.0)))
    results = race_behind_row_lock(
        test_settings,
        "SELECT 1 FROM app.drawing_revisions WHERE symbol = %s FOR UPDATE",
        (SYMBOL,),
        lambda: apply(state, put(2, line(1, 110.0), base=1))[0],
        lambda: apply(state, put(3, line(1, 120.0), base=1))[0],
    )
    applied, conflict = sorted(results, key=lambda result: result["status"])
    assert (applied["status"], conflict["status"]) == ("applied", "conflict")
    assert items(state) == [conflict["item"]] and state.get_drawings(SYMBOL).rev == 2


def test_resending_an_op_is_idempotent(state):
    apply(state, put(1, line(1, 100.0)))
    [again] = apply(state, put(1, line(1, 100.0)))
    assert (again["status"], again["rev"]) == ("duplicate", 1)
    assert state.get_drawings(SYMBOL).rev == 1

    apply(state, delete(2, 1, 1))
    [again] = apply(state, delete(2, 1, 1))
    assert (again["status"], again["rev"]) == ("duplicate", 2)


def test_same_line_edited_from_stale_state_conflicts(state):
    apply(state, put(1, line(1, 100.0)))
    apply(state, put(2, line(1, 110.0), base=1))
    [late] = apply(state, put(3, line(1, 120.0), base=1))
    assert late["status"] == "conflict" and late["rev"] == 2
    assert late["item"]["points"][0]["price_raw"] == 110.0
    assert items(state)[0]["points"][0]["price_raw"] == 110.0
    # 「用我的覆蓋」：以回傳的版本重送
    [forced] = apply(state, put(4, line(1, 120.0), base=late["rev"]))
    assert forced["status"] == "applied" and items(state)[0]["points"][0]["price_raw"] == 120.0


def test_conflict_does_not_block_other_lines_in_the_batch(state):
    apply(state, put(1, line(1)), put(2, line(2)))
    apply(state, put(3, line(1, 105.0), base=1))
    results = apply(state, put(4, line(1, 90.0), base=2), put(5, line(2, 90.0), base=2), put(6, line(3)))
    assert [r["status"] for r in results] == ["conflict", "applied", "applied"]


def test_delete_versus_edit_conflicts_both_ways(state):
    apply(state, put(1, line(1)), put(2, line(2)))
    apply(state, delete(3, 1, 2), put(4, line(2, 120.0), base=2))
    [edit_deleted, delete_edited] = apply(state, put(5, line(1, 99.0), base=2), delete(6, 2, 2))
    assert edit_deleted["status"] == "conflict" and "item" not in edit_deleted
    assert delete_edited["status"] == "conflict" and delete_edited["item"]["points"][0]["price_raw"] == 120.0
    assert [i["id"] for i in items(state)] == [uid(2)]


def test_undo_of_a_delete_revives_the_line(state):
    apply(state, put(1, line(1)))
    [gone] = apply(state, delete(2, 1, 1))
    assert items(state) == []
    [back] = apply(state, put(3, line(1), base=gone["rev"]))
    assert back["status"] == "applied" and items(state) == [line(1)]


def test_deleting_an_absent_line_changes_nothing(state):
    [result] = apply(state, delete(1, 9, 0))
    assert (result["status"], result["rev"]) == ("applied", 0)
    assert state.get_drawings(SYMBOL).rev == 0


def test_order_is_creation_order_and_survives_edits(state):
    apply(state, put(1, line(1)), put(2, line(2)), put(3, line(3)))
    apply(state, put(4, line(1, 130.0), base=3))
    assert [i["id"] for i in items(state)] == [uid(1), uid(2), uid(3)]


def test_incremental_read_lists_changes_and_deletions(state):
    apply(state, put(1, line(1)), put(2, line(2)), put(3, line(3)))
    apply(state, put(4, line(2, 120.0), base=3), delete(5, 1, 3))
    delta = state.get_drawings(SYMBOL, since_rev=3).to_contract()
    assert schema_errors("drawing", delta) == []
    assert (delta["since_rev"], delta["rev"], delta["deleted"]) == (3, 5, [uid(1)])
    assert [i["id"] for i in delta["items"]] == [uid(2)]
    unchanged = state.get_drawings(SYMBOL, since_rev=5).to_contract()
    assert unchanged["items"] == [] and unchanged["deleted"] == []


def test_since_rev_ahead_of_server_returns_everything(state):
    """資料庫由備份還原後版本變小：前端手上的版本比伺服器新，必須整份重來。"""
    apply(state, put(1, line(1)))
    full = state.get_drawings(SYMBOL, since_rev=99).to_contract()
    assert "since_rev" not in full and "deleted" not in full and len(full["items"]) == 1


def test_tombstones_expire_after_30_days_and_old_clients_get_a_full_read(state, clock):
    apply(state, put(1, line(1)), put(2, line(2)))
    apply(state, delete(3, 1, 2))
    clock.now = T0 + timedelta(days=29)
    apply(state, put(4, line(3)))
    assert state.get_drawings(SYMBOL, since_rev=2).deleted == [uid(1)]
    clock.now = T0 + timedelta(days=31)
    apply(state, put(5, line(4)))
    stale = state.get_drawings(SYMBOL, since_rev=2).to_contract()
    assert "since_rev" not in stale, "刪除紀錄已清掉，增量會漏掉刪除，必須回全量"
    assert "since_rev" in state.get_drawings(SYMBOL, since_rev=3).to_contract()


def test_batch_rules(state):
    with pytest.raises(ValueError, match="同一條線"):
        state.apply_drawing_ops(SYMBOL, [put(1, line(1)), put(2, line(1, 101.0))])
    ops = [put(n, line(n)) for n in range(1, 201)]
    apply(state, *ops)
    apply(state, *[put(n, line(n)) for n in range(201, 401)])
    apply(state, *[put(n, line(n)) for n in range(401, 501)])
    with pytest.raises(ValueError, match="500"):
        state.apply_drawing_ops(SYMBOL, [put(501, line(501))])
    assert len(items(state)) == 500
    apply(state, delete(502, 1, 500), put(503, line(501)))


def test_replace_all_requires_current_revision(state):
    apply(state, put(1, line(1)), put(2, line(2)))
    document = {"schema_version": 2, "symbol": SYMBOL, "interval": "1d", "items": [line(2), line(3)]}
    with pytest.raises(RevisionConflict) as caught:
        state.put_drawings(SYMBOL, document, base_rev=1)
    assert caught.value.rev == 2 and len(items(state)) == 2

    saved = state.put_drawings(SYMBOL, document, base_rev=2)
    assert [i.id for i in saved.items] == [uid(2), uid(3)]
    delta = state.get_drawings(SYMBOL, since_rev=2)
    assert [i.id for i in delta.items] == [uid(3)], "沒變的線不算改動"
    assert delta.deleted == [uid(1)]


def test_clear_is_a_soft_delete(state):
    assert state.delete_drawings(SYMBOL) is None
    apply(state, put(1, line(1)), put(2, line(2)))
    assert state.delete_drawings(SYMBOL) == 4
    assert items(state) == [] and state.get_drawings(SYMBOL, since_rev=2).deleted == [uid(1), uid(2)]
    assert state.delete_drawings(SYMBOL) is None


def test_symbols_are_independent(state):
    apply(state, put(1, line(1)))
    state.apply_drawing_ops("2317", [put(2, line(1, 50.0))])
    assert items(state)[0]["points"][0]["price_raw"] == 100.0
    assert state.get_drawings("2317").rev == 1


def test_users_are_independent(state, test_settings):
    """同一檔、同一條線的 id：版本、內容、刪除、增量都各算各的。"""
    other = open_store(test_settings, "family")
    apply(state, put(1, line(1)), put(2, line(2)))
    assert other.get_drawings(SYMBOL).rev == 0 and other.delete_drawings(SYMBOL) is None
    [result] = apply(other, put(1, line(1, 55.0)))  # 同一個 op_id 不得當成對方已送過
    assert (result["status"], result["rev"]) == ("applied", 1)
    apply(other, delete(3, 1, 1))
    assert [i["id"] for i in items(state)] == [uid(1), uid(2)] and state.get_drawings(SYMBOL).rev == 2
    assert items(state)[0]["points"][0]["price_raw"] == 100.0


def test_purging_tombstones_leaves_other_users_alone(state, test_settings, clock):
    other = open_store(test_settings, "family", clock=clock)
    for store in (state, other):
        apply(store, put(1, line(1)))
        apply(store, delete(2, 1, 1))
    clock.now = T0 + timedelta(days=31)
    apply(state, put(3, line(2)))
    unchanged = other.get_drawings(SYMBOL, since_rev=1).to_contract()
    assert unchanged["since_rev"] == 1 and unchanged["deleted"] == [uid(1)], "別人的刪除紀錄不該被清掉"


def test_ids_keep_their_original_case(state):
    item = line(1, id="ABCDEF00-0000-4000-8000-00000000000A")
    apply(state, put(1, item))
    assert items(state) == [item]
    again = put(1, item) | {"op_id": uid(1, "b").upper()}
    assert apply(state, again)[0]["status"] == "duplicate"
    apply(state, {"op_id": uid(2, "b"), "type": "delete", "id": item["id"].lower(), "base_rev": 1})
    assert state.get_drawings(SYMBOL, since_rev=1).deleted == [item["id"]]
