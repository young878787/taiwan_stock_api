"""自選／版面／線條的存取：CRUD、冪等 upsert、寫入前驗證、併發。"""

from __future__ import annotations

import sqlite3
import threading
import time
from functools import partial

import pytest
from pydantic import ValidationError
from userstate_support import example, schema_errors

from kstock.userstate import DrawingSet, UserStateStore, Watchlist, default_db_path, open_user_state


@pytest.fixture
def state(tmp_path) -> UserStateStore:
    return UserStateStore(tmp_path / "nested" / "app.sqlite3")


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


def test_drawings_one_row_per_symbol(state):
    doc = example("drawing", "valid_mixed_tools.json")
    assert state.get_drawings("2330") is None and state.delete_drawings("2330") is False
    state.put_drawings("2330", doc)
    assert state.get_drawings("2330").to_contract() == doc
    state.put_drawings("2330", DrawingSet.model_validate(doc | {"items": []}))
    assert state.get_drawings("2330").items == []
    assert schema_errors("drawing", state.get_drawings("2330").to_contract()) == []
    assert state.delete_drawings("2330") is True and state.get_drawings("2330") is None


def test_drawings_symbol_must_match_path(state):
    with pytest.raises(ValueError, match="symbol"):
        state.put_drawings("2317", example("drawing", "valid_mixed_tools.json"))
    assert state.get_drawings("2317") is None


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "app.sqlite3"
    doc = example("watchlist", "valid_core.json")
    UserStateStore(path).put_watchlist(doc)
    assert UserStateStore(path).get_watchlist(doc["id"]).to_contract() == doc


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


def test_stored_layout_stays_readable_after_catalog_change(state):
    """目錄日後移除指標時，舊版面仍讀得出來（目錄檢查只在寫入時）。"""
    doc = state.put_layout(example("layout", "valid_default.json")).to_contract()
    doc["indicators"] = [{"id": "removed_one", "params": {}}]
    with sqlite3.connect(state.path) as raw:
        import json

        raw.execute("UPDATE layouts SET body=?", (json.dumps(doc),))
    assert state.get_layout(doc["id"]).indicators[0].id == "removed_one"
    assert len(state.list_layouts()) == 1


def test_factory_uses_given_or_default_path(tmp_path, monkeypatch):
    from kstock.config.settings import Settings

    assert open_user_state(tmp_path / "x.sqlite3").path == tmp_path / "x.sqlite3"
    monkeypatch.setattr("kstock.userstate.store.settings", Settings(data_dir=tmp_path / "data"))
    assert default_db_path() == tmp_path / "data" / "app.sqlite3"
    assert open_user_state().path == tmp_path / "data" / "app.sqlite3"
    assert (tmp_path / "data" / "app.sqlite3").exists()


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


def test_two_connections_writing_concurrently_do_not_corrupt(tmp_path):
    path = tmp_path / "app.sqlite3"
    stores = [UserStateStore(path), UserStateStore(path)]
    base = example("watchlist", "valid_core.json")

    def writer(store, prefix):
        def run():
            for i in range(60):
                store.put_watchlist(base | {"id": f"{prefix}0000000-0000-4000-8000-{i:012d}"})
                store.put_watchlist(base | {"name": f"共用-{prefix}-{i}"})

        return run

    _run_threads(writer(stores[0], 1), writer(stores[1], 2), writer(stores[0], 3), writer(stores[1], 4))
    assert len(stores[0].list_watchlists()) == 4 * 60 + 1
    with sqlite3.connect(path) as raw:
        assert raw.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_writer_waits_for_lock_instead_of_failing(state):
    holder = sqlite3.connect(state.path, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")

    def release():
        time.sleep(0.3)
        holder.execute("COMMIT")

    _run_threads(release, lambda: state.put_watchlist(example("watchlist", "valid_core.json")))
    holder.close()
    assert len(state.list_watchlists()) == 1


def test_opening_up_to_date_database_does_not_wait_for_write_lock(state):
    holder = sqlite3.connect(state.path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        assert UserStateStore(state.path, busy_timeout=0).list_watchlists() == []
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_concurrent_first_open_of_new_database(tmp_path):
    for attempt in range(10):
        path = tmp_path / f"{attempt}.sqlite3"
        _run_threads(*[partial(UserStateStore, path)] * 8)
        assert UserStateStore(path).list_watchlists() == []
