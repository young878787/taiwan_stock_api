"""使用者資料：CRUD、清單順序、路徑與本體的一致性。"""

from __future__ import annotations

import pytest
from server_support import (
    LAYOUT_ID,
    WATCHLIST_ID,
    assert_contract,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    drawing_doc,
    layout_doc,
    settings,  # noqa: F401
    watchlist_doc,
)

OTHER_ID = "44444444-4444-4444-8444-444444444444"


@pytest.mark.parametrize(
    ("kind", "first_id", "document"),
    [("watchlists", WATCHLIST_ID, watchlist_doc), ("layouts", LAYOUT_ID, layout_doc)],
)
def test_crud(client, kind, first_id, document):  # noqa: F811
    base = f"/api/v2/user/{kind}"
    created = document(id=OTHER_ID, name="第二個")
    put = client.put(f"{base}/{OTHER_ID}", json=created)
    assert put.status_code == 200 and put.json() == created
    assert put.headers["cache-control"] == "no-store"
    listed = client.get(base).json()[kind]
    assert [item["id"] for item in listed] == [first_id, OTHER_ID]
    assert client.get(f"{base}/{OTHER_ID}").json() == created
    assert client.delete(f"{base}/{OTHER_ID}").status_code == 204
    assert client.delete(f"{base}/{OTHER_ID}").status_code == 404
    assert client.get(f"{base}/{OTHER_ID}").status_code == 404


def test_empty_lists(client):  # noqa: F811
    client.delete(f"/api/v2/user/watchlists/{WATCHLIST_ID}")
    response = client.get("/api/v2/user/watchlists")
    assert response.json() == {"watchlists": []}
    assert_contract(response, "api/watchlist_list")


def test_optional_fields_are_not_invented(client):  # noqa: F811
    body = layout_doc()
    assert client.put(f"/api/v2/user/layouts/{LAYOUT_ID}", json=body).json() == body


def test_layout_unknown_indicator_is_422(client):  # noqa: F811
    body = layout_doc(indicators=[{"id": "sar", "params": {}}])
    assert client.put(f"/api/v2/user/layouts/{LAYOUT_ID}", json=body).status_code == 422


def test_drawings_without_data_is_empty_set(client):  # noqa: F811
    response = client.get("/api/v2/user/drawings/2317")
    assert response.status_code == 200
    assert response.json() == {"schema_version": 1, "symbol": "2317", "interval": "1d", "items": []}
    assert_contract(response, "drawing")


def test_drawings_round_trip(client):  # noqa: F811
    body = drawing_doc("2317", updated_at="2026-12-22T09:00:00+08:00")
    assert client.put("/api/v2/user/drawings/2317", json=body).json() == body
    assert client.get("/api/v2/user/drawings/2317").json() == body
    assert client.delete("/api/v2/user/drawings/2317").status_code == 204
    assert client.get("/api/v2/user/drawings/2317").json()["items"] == []


def test_path_body_mismatch_is_422(client):  # noqa: F811
    for url, body in (
        (f"/api/v2/user/watchlists/{OTHER_ID}", watchlist_doc()),
        (f"/api/v2/user/layouts/{OTHER_ID}", layout_doc()),
        ("/api/v2/user/drawings/2317", drawing_doc("2330")),
    ):
        response = client.put(url, json=body)
        assert response.status_code == 422, url
        assert_contract(response, "api/error")
    assert client.get(f"/api/v2/user/watchlists/{OTHER_ID}").status_code == 404
