"""API 直接送出的檔案：K 線分塊（要登入）與前端 `web/dist`（不必登入）。"""

from __future__ import annotations

import sys
from pathlib import Path

import brotli
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_support import (  # noqa: E402
    assert_contract,
    chunk_url,
    clean_env,  # noqa: F401
    client,  # noqa: F401
    make_client,
    settings,  # noqa: F401
)

# ── K 線分塊：只送 bars/daily/，依 Accept-Encoding 送預壓檔 ──


def test_br_when_accepted(client, settings):  # noqa: F811
    url = chunk_url(client)
    name = url.rsplit("/", 1)[1]
    raw = (settings.serve_dir / "bars" / "daily" / name).read_bytes()
    packed = client.get(url, headers={"Accept-Encoding": "gzip, br"})
    assert packed.headers["content-encoding"] == "br" and packed.content == raw  # httpx 自動解壓
    assert int(packed.headers["content-length"]) == (settings.serve_dir / "bars" / "daily" / f"{name}.br").stat().st_size
    assert brotli.decompress((settings.serve_dir / "bars" / "daily" / f"{name}.br").read_bytes()) == raw
    for response in (packed, client.get(url, headers={"Accept-Encoding": "identity"})):
        assert response.headers["cache-control"] == "private, max-age=31536000, immutable"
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


# ── 前端 ──

INDEX, SCRIPT = b"<!doctype html><title>kstock</title>", b"export const a = 1;"


@pytest.fixture
def site(settings, tmp_path):  # noqa: F811
    """沒有登入的瀏覽器；`web/dist` 是假的建置結果。"""
    dist = tmp_path / "repo" / "web" / "dist"
    (dist / "assets").mkdir(parents=True)
    for path, content in ((dist / "index.html", INDEX), (dist / "assets" / "app-1a2b.js", SCRIPT)):
        path.write_bytes(content)
        path.with_name(f"{path.name}.br").write_bytes(brotli.compress(content))
    (dist / "assets" / "font-9z.woff2").write_bytes(b"wOF2")
    (dist / "secret.txt").write_text("不該送出")
    object.__setattr__(settings, "project_root", tmp_path / "repo")
    with make_client(settings, user=None) as test_client:
        yield test_client


def test_every_page_path_gets_the_same_index_without_signing_in(site):
    for path in ("/", "/index.html", "/login", "/some/deep/link", "/docs", "/favicon.ico", "/secret.txt", "/apix"):
        response = site.get(path)
        assert (response.status_code, response.content) == (200, INDEX), path
        assert response.headers["content-type"].startswith("text/html")
        assert response.headers["cache-control"] == "no-cache"
    assert site.head("/").status_code == 200


def test_assets_are_cached_for_long_and_sent_precompressed(site):
    packed = site.get("/assets/app-1a2b.js", headers={"Accept-Encoding": "gzip, br"})
    plain = site.get("/assets/app-1a2b.js", headers={"Accept-Encoding": "gzip"})
    assert packed.headers["content-encoding"] == "br" and "content-encoding" not in plain.headers
    for response in (packed, plain):
        assert response.content == SCRIPT
        assert response.headers["content-type"].startswith("text/javascript")
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert response.headers["vary"] == "Accept-Encoding"
    assert site.get("/assets/font-9z.woff2").headers["content-type"] == "font/woff2"


@pytest.mark.parametrize(
    "path",
    ["/assets", "/assets/", "/assets/gone-1.js", "/assets/..%2Findex.html", "/assets/%2e%2e/secret.txt", "/assets/a/b.js"],
)
def test_missing_assets_are_404_not_the_index(site, path):
    response = site.get(path)
    assert response.status_code == 404
    assert_contract(response, "api/error")


def test_symlinks_out_of_the_folder_are_not_followed(site, tmp_path):
    outside = tmp_path / "outside.js"
    outside.write_text("secret")
    (tmp_path / "repo" / "web" / "dist" / "assets" / "link-1.js").symlink_to(outside)
    assert site.get("/assets/link-1.js").status_code == 404


def test_only_the_frontend_is_public(site):
    """資料與功能路徑沒登入一律 401，連不存在的也是；編碼過的路徑不能繞過。"""
    for path in ("/api", "/api/", "/api/v2/nope", "/%61pi/v2/symbols", "/serve/x", "/metrics", "/metrics/x"):
        response = site.get(path)
        assert response.status_code == 401, path
        assert_contract(response, "api/error")
    assert site.post("/", json={}).status_code == 401


def test_signed_in_unknown_paths(site, settings):  # noqa: F811
    with make_client(settings) as client:  # noqa: F811
        for path in ("/api", "/api/v2/nope", "/serve/x", "/metrics/x"):
            assert client.get(path).status_code == 404, path
        assert client.post("/nowhere", json={}).status_code == 404


def test_frontend_not_built_yet(settings, tmp_path):  # noqa: F811
    object.__setattr__(settings, "project_root", tmp_path / "empty")
    with make_client(settings, user=None) as client:  # noqa: F811
        response = client.get("/")
        assert response.status_code == 503 and "pnpm -C web build" in response.json()["detail"]
