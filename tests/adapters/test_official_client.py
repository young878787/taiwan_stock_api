"""官方 HTTP 客戶端：錯誤分類、節流、保留最近一次原始回應。"""

from __future__ import annotations

import httpx
import pytest

from kstock.adapters.official import OfficialClient
from kstock.obs import NetworkError, RateLimited, UpstreamSchemaChanged

URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"


def _client(handler, **kwargs) -> OfficialClient:
    kwargs.setdefault("min_interval_s", 0)
    return OfficialClient(httpx.Client(transport=httpx.MockTransport(handler)), **kwargs)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (428, b"", RateLimited),
        (429, b"", RateLimited),
        (403, b"<html>", RateLimited),
        (200, b"\n <!DOCTYPE html><html>blocked</html>", RateLimited),
        (200, b'{"stat":"OK","data":[[', NetworkError),
        (503, b"", NetworkError),
        (404, b"", UpstreamSchemaChanged),
        (200, b"plain text", UpstreamSchemaChanged),
        (200, b"", UpstreamSchemaChanged),
    ],
)
def test_bad_responses_are_classified_and_kept(status, body, error):
    client = _client(lambda request: httpx.Response(status, content=body))
    with pytest.raises(error):
        client.get_json("twse", "MI_INDEX", URL, {"date": "20261221"})
    assert client.last is not None and client.last.body == body


def test_transport_failure_is_network_error_and_clears_last():
    calls = iter([httpx.Response(200, content=b"{}"), httpx.ReadTimeout("slow")])

    def handler(request):
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    client = _client(handler)
    client.get_json("twse", "MI_INDEX", URL)
    with pytest.raises(NetworkError):
        client.get_json("twse", "MI_INDEX", URL)
    assert client.last is None  # 沒收到內容時，不得把上一次的回應誤當現場


def test_throttle_is_per_host():
    now, slept = [100.0], []

    def sleep(seconds):
        slept.append(round(seconds, 6))
        now[0] += seconds

    client = _client(
        lambda request: httpx.Response(200, content=b"{}"), min_interval_s=6.0, sleep=sleep, monotonic=lambda: now[0]
    )
    client.get_json("twse", "a", URL)
    client.get_json("tpex", "b", "https://www.tpex.org.tw/x")
    assert slept == []
    now[0] += 2.0
    client.get_json("twse", "a", URL)
    client.get_json("twse", "a", URL)
    assert slept == [4.0, 6.0]
    assert client.requests == 4
