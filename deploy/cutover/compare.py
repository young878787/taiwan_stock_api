"""切換前後的回應比對（驗收 R1、R2、R3）。切換驗收通過後整個 `deploy/cutover/` 刪除。

    uv run python deploy/cutover/compare.py save  --file <檔案>                  # 切換前，舊服務還在跑
    uv run python deploy/cutover/compare.py check --file <檔案> --username <帳號>  # 切換後；密碼互動輸入

行情逐位元組比對；自選、版面、線條與工作紀錄比對 JSON 內容。資料版本變了（中間跑過採集）就無法比對行情。
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx

SYMBOLS = ("2330", "2317", "0050", "2454", "1101", "2881", "2603", "3008", "6488", "8069",
           "2412", "1301", "5347", "2002", "2308", "2882", "3711", "1216", "2303", "2891")
FILES = ("bars/{}?interval=1d&format=json", "bars/{}?interval=1d&format=kbr", "bars/{}?interval=1d&adjust=forward",
         "chips/{}?kind=institutional", "chips/{}?kind=margin", "symbols/{}/meta", "quotes?symbols={}")
MARKET = ("symbols", "universe/market-cap?limit=100", *(path.format(s) for s in SYMBOLS for path in FILES))
PERSONAL = ("user/watchlists", "user/layouts", *(f"user/drawings/{s}?since_rev=0" for s in SYMBOLS))
SYSTEM = ("system/jobs", "system/alerts")


def fetch(client: httpx.Client, path: str) -> str:
    response = client.get(f"/api/v2/{path}")
    if response.status_code == 401:
        raise SystemExit("要先登入：請加 --username")
    return f"{response.status_code} {response.content.hex()}"


def same(path: str, before: str, after: str) -> bool:
    if path in MARKET:
        return before == after
    (code, body), (other, content) = before.split(" "), after.split(" ")
    return code == other and json.loads(bytes.fromhex(body)) == json.loads(bytes.fromhex(content))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="切換前後的回應比對")
    parser.add_argument("action", choices=("save", "check"))
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8010")
    parser.add_argument("--username")
    args = parser.parse_args(argv)
    with httpx.Client(base_url=args.url, timeout=30) as client:
        if args.username:
            login = client.post("/api/v2/auth/login", json={"username": args.username, "password": getpass.getpass("密碼：")})
            if login.status_code != 200:
                raise SystemExit(f"登入失敗（HTTP {login.status_code}）")
        now = {path: fetch(client, path) for path in (*MARKET, *PERSONAL, *SYSTEM)}
    if args.action == "save":
        args.file.write_text(json.dumps(now), encoding="utf-8")
        print(f"已存 {len(now)} 個回應到 {args.file}")
        return 0
    before = json.loads(args.file.read_text(encoding="utf-8"))
    different = [path for path in now if not same(path, before[path], now[path])]
    for path in different:
        print(f"不同：{path}")
    print(f"{len(now) - len(different)}／{len(now)} 個相同")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
