"""自選／版面／線條的存取：CRUD、冪等 upsert、寫入前驗證、併發。"""

from __future__ import annotations

import json
import threading
import time

import pytest
from pydantic import ValidationError
from userstate_support import example, open_store, schema_errors

from kstock import db
from kstock.userstate import UserStateStore, Watchlist


@pytest.fixture
def state(test_settings) -> UserStateStore:
    return open_store(test_settings)


@pytest.mark.parametrize(
    ("kind", "name", "filename"),
    [("watchlist", "watchlist", "valid_core.json"), ("layout", "layout", "valid_default.json")],
)
def test_crud_by_id_is_idempotent(state, kind, name, filename):
    doc = example(name, filename)
    get, put, delete, listing = (
        getattr(state, f"get_{kind}"),
        getattr(state, f"put_{kind}"),
        getattr(state, f"delete_{kind}"),
        getattr(state, f"list_{kind}s"),
    )
    assert listing() == [] and get(doc["id"]) is None and delete(doc["id"]) is False

    assert put(doc).to_contract() == doc
    put(doc)
    put(doc | {"id": doc["id"].upper()})  # UUID 大小寫視為同一筆
    assert len(listing()) == 1

    other = doc | {"id": "00000000-0000-4000-8000-000000000001", "name": "第二組"}
    put(other)
    put(doc | {"name": "改名"})
    assert [item.name for item in listing()] == ["改名", "第二組"]  # 依建立順序，更新不換位
    assert get(doc["id"]).name == "改名"
    assert schema_errors(name, get(doc["id"]).to_contract()) == []

    assert delete(doc["id"]) is True
    assert get(doc["id"]) is None and len(listing()) == 1


def test_drawings_symbol_must_match_path(state):
    with pytest.raises(ValueError, match="symbol"):
        state.put_drawings("2317", example("drawing", "valid_mixed_tools.json"), base_rev=0)
    assert state.get_drawings("2317").items == []


def test_data_survives_reopen(state, test_settings):
    doc = example("watchlist", "valid_core.json")
    state.put_watchlist(doc)
    db.close_all()
    assert open_store(test_settings).get_watchlist(doc["id"]).to_contract() == doc


def test_invalid_documents_are_not_written(state):
    with pytest.raises(ValidationError):
        state.put_watchlist(example("watchlist", "invalid_duplicate_symbols.json"))
    mutated = Watchlist.model_validate(example("watchlist", "valid_core.json"))
    mutated.symbols.append(mutated.symbols[0])  # 建立後才改壞：寫入前仍要擋
    with pytest.raises(ValidationError):
        state.put_watchlist(mutated)
    assert state.list_watchlists() == []


def test_layout_with_unknown_indicator_is_not_written(state):
    doc = example("layout", "valid_default.json")
    doc["indicators"] = [{"id": "vwap", "params": {}}]
    with pytest.raises(ValidationError):
        state.put_layout(doc)
    assert state.list_layouts() == []


def test_stored_layout_stays_readable_after_catalog_change(state, test_settings):
    """目錄日後移除指標時，舊版面仍讀得出來（目錄檢查只在寫入時）。"""
    doc = state.put_layout(example("layout", "valid_default.json")).to_contract()
    doc["indicators"] = [{"id": "removed_one", "params": {}}]
    with db.open_database(test_settings).connection() as raw:
        raw.execute("UPDATE app.layouts SET body = %s::jsonb", (json.dumps(doc),))
    assert state.get_layout(doc["id"]).indicators[0].id == "removed_one"
    assert len(state.list_layouts()) == 1


# ---------------------------------------------------------------- 併發


def _run_threads(*targets):
    errors: list[BaseException] = []

    def wrap(target):
        try:
            target()
        except BaseException as exc:  # 執行緒內的例外要帶回主執行緒
            errors.append(exc)

    threads = [threading.Thread(target=wrap, args=(t,)) for t in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert errors == []


def test_two_devices_writing_concurrently_lose_nothing(state, test_settings):
    stores = [state, open_store(test_settings)]
    base = example("watchlist", "valid_core.json")

    def writer(store, prefix):
        def run():
            for i in range(60):
                store.put_watchlist(base | {"id": f"{prefix}0000000-0000-4000-8000-{i:012d}"})
                store.put_watchlist(base | {"name": f"共用-{prefix}-{i}"})

        return run

    _run_threads(writer(stores[0], 1), writer(stores[1], 2), writer(stores[0], 3), writer(stores[1], 4))
    assert len(stores[0].list_watchlists()) == 4 * 60 + 1


def test_writer_waits_for_lock_instead_of_failing(state, test_settings):
    doc = example("watchlist", "valid_core.json")
    state.put_watchlist(doc)
    held = threading.Event()

    def hold():
        with db.open_database(test_settings).transaction() as conn:
            conn.execute("SELECT 1 FROM app.watchlists FOR UPDATE")
            held.set()
            time.sleep(0.3)

    def write():
        held.wait(10)
        state.put_watchlist(doc | {"name": "等到了"})

    _run_threads(hold, write)
    assert state.get_watchlist(doc["id"]).name == "等到了"


def test_same_ids_belong_to_each_user_separately(state, test_settings):
    """兩個人的文件 id 相同（例如瀏覽器內建的預設版面）也互不影響。"""
    other = open_store(test_settings, "family")
    doc = example("watchlist", "valid_core.json")
    state.put_watchlist(doc)
    assert other.get_watchlist(doc["id"]) is None and other.delete_watchlist(doc["id"]) is False
    other.put_watchlist(doc | {"name": "家人的"})
    assert state.get_watchlist(doc["id"]).to_contract() == doc
    assert other.delete_watchlist(doc["id"]) and state.get_watchlist(doc["id"]) is not None
