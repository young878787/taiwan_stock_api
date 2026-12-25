"""帳號：名稱唯一、密碼規則與雜湊格式、跨使用者查詢只算啟用中的帳號。"""

from __future__ import annotations

import pytest
from userstate_support import example

from conftest import USER_PASSWORD, ensure_user

from kstock.userstate import AccountError, Accounts, PasswordRejected, UserStates, passwords


@pytest.fixture
def accounts(test_settings) -> Accounts:
    return Accounts(test_settings)


def test_names_are_unique_ignoring_case_and_width(accounts):
    created = accounts.create("Owner", USER_PASSWORD, "admin")
    assert created.is_admin and accounts.find("ｏｗｎｅｒ") == created
    with pytest.raises(AccountError, match="已存在"):
        accounts.create("OWNER", USER_PASSWORD)
    with pytest.raises(AccountError, match="沒有帳號"):
        accounts.find("nobody")


@pytest.mark.parametrize("name", ["", "  ", "a b", "x" * 33, "a\0b", "a\nb"])
def test_bad_names_are_rejected(accounts, name):
    with pytest.raises(AccountError):
        accounts.create(name, USER_PASSWORD)
    assert accounts.list() == []


@pytest.mark.parametrize("password", ["", "short", "x" * 129])
def test_password_length(accounts, password):
    with pytest.raises(PasswordRejected):
        accounts.create("owner", password)


def test_hash_keeps_its_own_cost(monkeypatch):
    old = passwords.hash_password("correct")
    monkeypatch.setattr(passwords, "COST", passwords.Cost(5, 8, 1))
    assert passwords.verify_password("correct", old) and not passwords.verify_password("wrong", old)
    assert passwords.hash_password("correct").startswith("scrypt$5,8,1$")
    assert passwords.hash_password("correct") != passwords.hash_password("correct")


def test_real_cost_works():
    """正式參數要跑得動（測試平常用低成本）。"""
    stored = "scrypt$15,8,3$" + "$".join(passwords.hash_password("x").split("$")[2:])
    assert passwords.verify_password("y", stored) is False


def test_watched_symbols_are_per_user_and_skip_disabled_accounts(test_settings, accounts):
    states = UserStates(test_settings)
    doc = example("watchlist", "valid_core.json")
    for name, lists in (("a", [["2330", "2317"], ["2317", "0050"]]), ("b", [["2330"]]), ("c", [["1101"]])):
        store = states.of(ensure_user(test_settings, name).id)
        for i, symbols in enumerate(lists):
            store.put_watchlist({"id": f"0000000{i}-0000-4000-8000-000000000001", "name": "x", "symbols": symbols,
                                 "updated_at": doc["updated_at"]})
    accounts.set_disabled(accounts.find("c").id, True)
    assert states.watched_symbols() == [["2330", "2317", "0050"], ["2330"]]


@pytest.mark.parametrize(
    "act", [lambda a, uid: a.set_disabled(uid, True), lambda a, uid: a.set_password(uid, USER_PASSWORD + "-new")]
)
def test_disabling_or_changing_password_only_signs_out_that_user(accounts, act):
    owner, family = (accounts.create(name, USER_PASSWORD) for name in ("owner", "family"))
    devices = [accounts.open_session(family.id) for _ in range(2)]
    kept = accounts.open_session(owner.id)
    act(accounts, family.id)
    assert [accounts.session_user(token) for token in devices] == [None, None]
    assert accounts.session_user(kept) == owner
