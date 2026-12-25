"""`kstock.ops user`：建立、列出、停用、啟用帳號與重設密碼。密碼只以互動方式輸入，不收命令列參數。"""

from __future__ import annotations

import argparse
import getpass
from typing import TextIO

from kstock.config.settings import Settings
from kstock.obs import TAIPEI
from kstock.userstate import Accounts
from kstock.userstate.passwords import check_new

_ROLES = {"admin": "管理者", "member": "一般"}


def add_parser(commands) -> None:
    actions = commands.add_parser("user", help="帳號管理").add_subparsers(dest="action", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        command = actions.add_parser(name, help=help_text)
        command.add_argument("username")
        return command

    add("add", "建立帳號（密碼互動輸入）").add_argument("--admin", action="store_true", help="可看日誌、工作紀錄與告警明細")
    add("passwd", "重設密碼，並登出該帳號的所有裝置")
    add("disable", "停用帳號並立即登出；資料保留")
    add("enable", "重新啟用帳號")
    actions.add_parser("list", help="列出帳號")


def _new_password() -> str:
    password = getpass.getpass("新密碼：")
    check_new(password)
    if getpass.getpass("再輸入一次：") != password:
        raise ValueError("兩次輸入的密碼不同")
    return password


def _list(accounts: Accounts, out: TextIO) -> int:
    rows = accounts.list()
    for row in rows:
        used = row.last_used_at.astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M") if row.last_used_at else "-"
        state = "已停用" if row.disabled_at else "使用中"
        print(f"{row.user.username}　{_ROLES[row.user.role]}　{state}　最後使用 {used}", file=out)
    if not rows:
        print("還沒有帳號；用 user add <名稱> --admin 建立第一個", file=out)
    return 0


def run(args: argparse.Namespace, settings: Settings, out: TextIO) -> int:
    accounts = Accounts(settings)
    if args.action == "list":
        return _list(accounts, out)
    if args.action == "add":
        user = accounts.create(args.username, _new_password(), "admin" if args.admin else "member")
        print(f"已建立{_ROLES[user.role]}帳號 {user.username}", file=out)
        return 0
    user = accounts.find(args.username)
    if args.action == "passwd":
        accounts.set_password(user.id, _new_password())
        print(f"已重設 {user.username} 的密碼，所有裝置都要重新登入", file=out)
    else:
        disabled = args.action == "disable"
        accounts.set_disabled(user.id, disabled)
        print(f"已停用 {user.username} 並登出所有裝置" if disabled else f"已啟用 {user.username}", file=out)
    return 0
