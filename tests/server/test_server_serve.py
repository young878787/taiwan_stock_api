"""開發模式的 /serve：只公開 bars/，依 Accept-Encoding 送預壓檔。"""

from __future__ import annotations

import brotli
import pytest
from server_support import (
    chunk_url,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    make_client,
    settings,  # noqa: F401
)


def test_br_when_accepted(client, settings):  # noqa: F811
    url = chunk_url(client)
    name = url.rsplit("/", 1)[1]
    raw = (settings.serve_dir / "bars" / "daily" / name).read_bytes()
    packed = client.get(url, headers={"Accept-Encoding": "gzip, br"})
    assert packed.headers["content-encoding"] == "br" and packed.content == raw  # httpx 自動解壓
    assert int(packed.headers["content-length"]) == (settings.serve_dir / "bars" / "daily" / f"{name}.br").stat().st_size
    assert brotli.decompress((settings.serve_dir / "bars" / "daily" / f"{name}.br").read_bytes()) == raw
    for response in (packed, client.get(url, headers={"Accept-Encoding": "identity"})):
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert response.headers["vary"] == "Accept-Encoding"
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.content == raw


@pytest.mark.parametrize("accept", ["gzip", "br;q=0", "", "brx"])
def test_identity_otherwise(client, accept):  # noqa: F811
    response = client.get(chunk_url(client), headers={"Accept-Encoding": accept})
    assert response.status_code == 200 and "content-encoding" not in response.headers


def test_head(client):  # noqa: F811
    response = client.head(chunk_url(client))
    assert response.status_code == 200 and response.content == b""


@pytest.mark.parametrize(
    "path",
    [
        "/serve/manifest.json",
        "/serve/symbols.json",
        "/serve/meta/2330.json",
        "/serve/bars/daily/..%2F..%2Fmanifest.json",
        "/serve/bars/daily/%2e%2e",
        "/serve/bars/manifest.json",
        "/serve/bars/daily/manifest.json",
    ],
)
def test_nothing_else_is_public(client, path):  # noqa: F811
    assert client.get(path).status_code == 404


def test_br_name_is_not_requestable_and_symlink_blocked(client, settings):  # noqa: F811
    url = chunk_url(client)
    assert client.get(f"{url}.br").status_code == 404
    link = settings.serve_dir / "bars" / "daily" / "2330.tail.ffffffffffffffff.kbr"
    link.symlink_to(settings.serve_dir / "manifest.json")
    assert client.get("/serve/bars/daily/2330.tail.ffffffffffffffff.kbr").status_code == 404


def test_not_mounted_outside_dev(settings):  # noqa: F811
    with make_client(settings) as plain:
        assert plain.get(chunk_url(plain)).status_code == 404
