"""重產積木目錄：`uv run python -m kstock.backtest.blocks`；`--check` 只比對，不寫檔。"""

from __future__ import annotations

import argparse
import json
import sys

from kstock.backtest.blocks.catalog import FILE_NAME, build_catalog
from kstock.config.settings import settings


def render() -> str:
    return json.dumps(build_catalog(), ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m kstock.backtest.blocks", description=__doc__)
    parser.add_argument("--check", action="store_true", help="目錄與程式不一致時以非零結束")
    check = parser.parse_args().check
    path = settings.contracts_dir / FILE_NAME
    if check:
        same = path.exists() and path.read_text(encoding="utf-8") == render()
        sys.stdout.write("積木目錄是最新的\n" if same else f"{path} 與程式不一致，請重產\n")
        return 0 if same else 1
    path.write_text(render(), encoding="utf-8")
    sys.stdout.write(f"已寫入 {path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
