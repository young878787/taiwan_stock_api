"""使用者資料：CRUD、清單順序、路徑與本體的一致性；線條事件（SSE）。"""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from server_support import (
    ITEM_ID,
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

from kstock.server.routers.user.events import _QUEUE_SIZE, EventHub
from kstock.userstate import DrawingEvent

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
    assert response.json() == {"schema_version": 2, "symbol": "2317", "interval": "1d", "rev": 0, "items": []}
    assert_contract(response, "drawing")


def test_drawings_round_trip(client):  # noqa: F811
    url, body = "/api/v2/user/drawings/2317", drawing_doc("2317")
    saved = client.put(f"{url}?base_rev=0", json=body).json()
    assert saved == {**body, "rev": 1} and client.get(url).json() == saved
    assert client.delete(url).status_code == 204
    assert client.get(url).json()["items"] == []
    assert client.get(f"{url}?since_rev=1").json()["deleted"] == [body["items"][0]["id"]]


def test_path_body_mismatch_is_422(client):  # noqa: F811
    for url, body in (
        (f"/api/v2/user/watchlists/{OTHER_ID}", watchlist_doc()),
        (f"/api/v2/user/layouts/{OTHER_ID}", layout_doc()),
        ("/api/v2/user/drawings/2317?base_rev=0", drawing_doc("2330")),
    ):
        response = client.put(url, json=body)
        assert response.status_code == 422, url
        assert_contract(response, "api/error")
    assert client.get(f"/api/v2/user/watchlists/{OTHER_ID}").status_code == 404


CLIENT = "aaaaaaaa-0000-4000-8000-000000000001"
URL = "/api/v2/user/drawings/2330"


# ── 線條事件（SSE）：寫入即廣播、心跳、慢讀者斷線、停止時結束、不計入延遲指標 ──


def _op(n: int, **fields) -> dict:
    return {"op_id": f"bbbbbbbb-0000-4000-8000-{n:012d}", **fields}


def _capture(client) -> list[dict]:  # noqa: F811
    events: list[dict] = []
    client.app.state.event_hub.publish = lambda event: events.append(event.to_contract())
    return events


def test_only_effective_writes_are_announced(client):  # noqa: F811
    events = _capture(client)
    item = drawing_doc()["items"][0]
    put = {"client_id": CLIENT, "ops": [_op(1, type="put", item={**item, "locked": True}, base_rev=1)]}
    assert client.post(f"{URL}/ops", json=put).json()["results"][0]["status"] == "applied"
    assert client.post(f"{URL}/ops", json=put).json()["results"][0]["status"] == "duplicate"
    stale = {"client_id": CLIENT, "ops": [_op(2, type="delete", id=ITEM_ID, base_rev=1)]}
    conflict = client.post(f"{URL}/ops", json=stale).json()["results"][0]
    assert conflict["status"] == "conflict" and conflict["item"]["locked"] is True
    assert events == [{"symbol": "2330", "rev": 2, "client_id": CLIENT}]

    client.put(f"{URL}?base_rev=2", json=drawing_doc(items=[]))
    client.put(f"{URL}?base_rev=3", json=drawing_doc(items=[]))  # 內容沒變，不通知
    assert events[1:] == [{"symbol": "2330", "rev": 3, "client_id": None}]


def test_event_reaches_an_open_stream(client):  # noqa: F811
    """寫入在另一個執行緒：等到串流掛上才送，送完由伺服器端結束串流。"""
    hub = client.app.state.event_hub

    def write() -> None:
        while hub.subscribers == 0:
            pass
        item = drawing_doc()["items"][0]
        body = {"client_id": CLIENT, "ops": [_op(1, type="put", item=item, base_rev=1)]}
        client.app.state.user_store.apply_drawing_ops("2330", body["ops"])
        hub.publish(DrawingEvent(symbol="2330", rev=2, client_id=CLIENT))
        hub.close()

    writer = threading.Thread(target=write)
    writer.start()
    text = client.get("/api/v2/user/events").text
    writer.join()
    assert text.startswith("retry: 2000\n")
    [data] = [line.removeprefix("data: ") for line in text.splitlines() if line.startswith("data: ")]
    assert json.loads(data) == {"symbol": "2330", "rev": 2, "client_id": CLIENT}
    assert "event: drawings\n" in text and hub.subscribers == 0


def test_heartbeat_and_slow_reader():
    async def scenario() -> None:
        hub = EventHub()
        stream = hub.stream(heartbeat_s=0.01)
        assert ": connected" in await anext(stream)
        assert await anext(stream) == ": ping\n\n"
        for rev in range(_QUEUE_SIZE + 1):
            hub.publish(DrawingEvent(symbol="2330", rev=rev, client_id=None))
        await asyncio.sleep(0)
        assert [message async for message in stream] == [], "讀不及就結束串流，前端重連後取增量"
        assert hub.subscribers == 0

    asyncio.run(scenario())


def test_stream_is_not_counted_as_latency(client):  # noqa: F811
    threading.Timer(0.1, client.app.state.event_hub.close).start()
    client.get("/api/v2/user/events")
    metrics = client.get("/metrics").text
    assert 'api_requests_total{method="GET",route="/api/v2/user/events",status="200"}' in metrics
    assert not [line for line in metrics.splitlines() if line.startswith("api_latency") and "/user/events" in line]


def test_metrics_label_uses_the_full_route_template(client):  # noqa: F811
    client.get(URL)
    assert 'route="/api/v2/user/drawings/{symbol}"' in client.get("/metrics").text
