"""`kbt` 的入口：解析指令、把錯誤轉成看得懂的訊息與結束碼。

結束碼：0 成功、1 內部錯誤、2 設定或資料有誤、130 使用者中斷。
"""

from __future__ import annotations

import argparse
import importlib
import os
import shlex
import sys
import traceback
from collections.abc import Callable, Sequence

from kstock.backtest.cli.text import clear_progress, progress
from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings

OK, BUG, INVALID, INTERRUPTED = 0, 1, 2, 130

_MODULES = {
    "run": "commands", "check": "commands", "optimize": "optimize",
    "history": "records", "show": "records", "compare": "records",
    "new": "info", "list": "info", "fields": "info", "status": "info",
}
_EPILOG = """\
常用順序：
  kbt new my_idea            建立策略，改 strategy/my_idea/ 的兩個檔案
  kbt run my_idea            回測
  kbt optimize my_idea       參數最佳化
  kbt history                歷史結果
使用手冊：docs/guides/backtest_cli.md"""


def _workers(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("要 1 以上的整數")
    return int(text)


def _calculation(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("strategy", metavar="策略", help="strategy/ 底下的名稱，或策略資料夾的路徑")
    parser.add_argument("--config", metavar="檔案", help="換一份設定檔")
    parser.add_argument("--symbols", nargs="+", metavar="代碼", help="臨時換股票：2330 2317，或 top100、liquid100、all")
    parser.add_argument("--start", metavar="日期", help="起始日，YYYY-MM-DD")
    parser.add_argument("--end", metavar="日期", help="結束日，YYYY-MM-DD")
    parser.add_argument("--capital", type=float, metavar="元", help="期初資金")
    parser.add_argument("--slippage-bps", type=float, metavar="BPS", help="單邊滑價，萬分之一")
    parser.add_argument("--price-limits", choices=("on", "off"), help="模擬漲停買不到、跌停賣不掉；沒寫就依設定檔，設定檔沒寫為 off")
    parser.add_argument("--max-weight", type=float, metavar="比重", help="單檔買進金額占權益的上限，例如 0.15；策略要有 weight 方法")
    parser.add_argument("--set", action="append", metavar="名稱=數值", help="覆寫策略參數或出場設定，可重複")


def _output(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="標準輸出只有 JSON，進度走標準錯誤")
    parser.add_argument("--no-save", action="store_true", help="不保存結果")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kbt", description="台股回測命令列工具：Python 策略＋TOML 設定，讀本機行情計算。",
        epilog=_EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="name", metavar="指令", required=True)

    found = commands.add_parser("new", help="建立附註解的策略，馬上能跑")
    found.add_argument("strategy", metavar="名稱")
    found.add_argument("--template", choices=("single", "portfolio"), default="single", help="single 指定股票（預設）；portfolio 市值前 100 名")
    commands.add_parser("list", help="列出策略與各自最近一次結果")
    commands.add_parser("fields", help="可用的資料欄位、何時可得，以及 ta 函式")
    found = commands.add_parser("run", help="回測，顯示摘要並保存")
    _calculation(found)
    _output(found)
    found = commands.add_parser("check", help="只檢查策略與設定，不回測")
    _calculation(found)

    found = commands.add_parser("optimize", help="參數最佳化；Ctrl-C 保留已完成的組合")
    _calculation(found)
    _output(found)
    found.add_argument("--params", nargs="+", metavar="參數", help="要搜尋的參數，省略時搜尋全部")
    found.add_argument("--workers", type=_workers, default=8, metavar="N", help="執行緒數，預設 8；減少可以省記憶體")

    found = commands.add_parser("history", help="歷史結果，新到舊")
    found.add_argument("strategy", nargs="?", metavar="策略", help="只看這個策略")
    found = commands.add_parser("show", help="重看一份結果")
    found.add_argument("run", metavar="編號", help="完整編號、開頭幾碼，或 last")
    found.add_argument("--trades", action="store_true", help="列出交易明細")
    found.add_argument("--symbol", metavar="代碼", help="只列這檔的交易明細")
    found = commands.add_parser("compare", help="並排比較幾份結果")
    found.add_argument("runs", nargs="+", metavar="編號", help="兩個以上的編號")

    commands.add_parser("status", help="資料位置、版本與各表涵蓋日期")
    return parser


def _handler(name: str) -> Callable[..., int]:
    """用到才載入：`kbt --help` 不必等編譯核心。"""
    return getattr(importlib.import_module(f"kstock.backtest.cli.{_MODULES[name]}"), {"list": "list_strategies"}.get(name, name))


def _user_errors() -> tuple[type[Exception], ...]:
    from kstock.backtest.blocks.evaluate import StrategyError
    from kstock.backtest.panel import PanelError
    from kstock.backtest.sim import CostError
    from kstock.backtest.strategy.errors import StrategyProblem

    return StrategyProblem, StrategyError, PanelError, CostError


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = _parser().parse_args(argv)
    try:
        code = _handler(args.name)(args, settings or default_settings, progress(), shlex.join(["kbt", *argv]))
        sys.stdout.flush()
        return code
    except BrokenPipeError:  # 接到 head、less 之類的程式，對方先關閉：不是錯誤
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # 結束時的自動輸出才不會再失敗一次
        return OK
    except KeyboardInterrupt:
        clear_progress()
        print("已中斷，沒有保存結果", file=sys.stderr)
        return INTERRUPTED
    except MemoryError:
        clear_progress()
        print("記憶體不足：請縮小股票範圍、縮短期間，或用 --workers 減少同時計算的組數", file=sys.stderr)
        return BUG
    except Exception as exc:
        clear_progress()
        if isinstance(exc, _user_errors()):
            print(f"錯誤：{exc}", file=sys.stderr)
            return INVALID
        traceback.print_exc()
        print("內部錯誤：這不是設定的問題，請保留上面的訊息", file=sys.stderr)
        return BUG
