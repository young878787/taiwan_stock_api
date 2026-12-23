"""HB-12：每一條連外的路都要被擋下（用保留網域，擋不住也連不到真實主機）。"""

from __future__ import annotations

import asyncio

import httpx
import pytest

URL = "http://blocked.invalid/"


def test_httpx_is_blocked():
    with pytest.raises(RuntimeError, match="HB-12"):
        httpx.get(URL)


def test_curl_cffi_is_blocked():
    requests = pytest.importorskip("curl_cffi.requests")
    with pytest.raises(RuntimeError, match="HB-12"):
        requests.get(URL)


def test_curl_cffi_async_is_blocked():
    requests = pytest.importorskip("curl_cffi.requests")

    async def fetch():
        async with requests.AsyncSession() as session:
            await session.get(URL)

    with pytest.raises(RuntimeError, match="HB-12"):
        asyncio.run(fetch())
