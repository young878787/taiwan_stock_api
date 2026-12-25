#!/usr/bin/env bash
# 安裝或升級正式版：建置前端 → 換使用者層 unit → 重啟 → 檢查健康。可重複執行；任何一步失敗就停。
# 前置（建資料庫、.env、uv sync --all-groups）見 docs/guides/operations.md。
#   deploy/install.sh           安裝並重啟
#   deploy/install.sh --check   只檢查前置條件與 unit 內容，不建置、不安裝、不重啟
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PYTHON=$ROOT/.venv/bin/python
UNIT_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
UNITS=(kstock-collector.service kstock-api.service kstock-backtest.service)
HEALTH_WAIT_S=60

step() { printf '\n== %s\n' "$*"; }
fail() { printf '錯誤：%s\n' "$*" >&2; exit 1; }

case ${1:-} in "" | --check) ;; *) fail "不認得的參數：$1" ;; esac
[[ $EUID -ne 0 ]] || fail "請用一般帳號執行（服務裝在使用者層，不需要 sudo）"

step "檢查前置條件"
cd "$ROOT"
[[ -x $PYTHON ]] || fail "沒有 .venv：先執行 uv sync --all-groups"
[[ -f .env ]] || fail "沒有 .env：從 deploy/env.example 複製後填寫"
[[ $(stat -c %a .env) == 600 ]] || fail ".env 含密碼，權限要是 600：chmod 600 .env"
# 舊版把盤中行情開關寫在 unit 裡；換 unit 之前要先搬到 .env，否則會不知不覺關掉
if grep -qs '^Environment=KSTOCK_LIVE_SOURCE=mis' "$UNIT_DIR/kstock-api.service" && ! grep -q '^KSTOCK_LIVE_SOURCE=' .env; then
  fail "目前的 unit 開著盤中行情，但 .env 沒有寫：在 .env 加一行 KSTOCK_LIVE_SOURCE=mis（不要開就寫 off）"
fi
"$PYTHON" -m kstock.ops user list || fail "資料庫不能用（原因見上一行）"
DATA=$("$PYTHON" -c 'from kstock.config.settings import settings; print(settings.data_dir.resolve())')
SCHEME=$("$PYTHON" -c 'from kstock.config.settings import settings; print("https" if settings.tls_cert else "http")')
for path in "$ROOT" "$DATA"; do
  [[ $path =~ ^[A-Za-z0-9_./-]+$ ]] || fail "路徑只能有英數與 _ . / -：$path"
done
mkdir -p "$DATA"

rendered=$(mktemp -d)
trap 'rm -rf "$rendered"' EXIT
for unit in "${UNITS[@]}"; do
  sed -e "s|@KSTOCK_ROOT@|$ROOT|g" -e "s|@KSTOCK_DATA_DIR@|$DATA|g" "deploy/$unit" > "$rendered/$unit"
done
systemd-analyze --user verify "${UNITS[@]/#/$rendered/}"
if [[ ${1:-} == --check ]]; then
  step "前置條件都符合（沒有做任何變更）"
  exit 0
fi

step "建置前端"
pnpm -C web install --frozen-lockfile
pnpm -C web build

step "安裝並重啟服務"
mkdir -p "$UNIT_DIR"
install -m 644 "${UNITS[@]/#/$rendered/}" "$UNIT_DIR/"
systemctl --user daemon-reload
systemctl --user enable "${UNITS[@]}"
# collector 送出 READY 才算啟動完成；起不來時這裡就會失敗
systemctl --user restart "${UNITS[@]}" || fail "服務起不來：journalctl --user -u kstock-collector -u kstock-api -u kstock-backtest -n 50"

step "檢查健康"
port=$(sed -n 's/^ExecStart=.*--port \([0-9]*\).*/\1/p' "$rendered/kstock-api.service")
url=$SCHEME://localhost:$port
# 憑證是發給區網名稱的，從本機檢查時不驗名稱
until curl -fsSk -o /dev/null --max-time 5 "$url/" 2>/dev/null; do
  ((SECONDS_WAITED = ${SECONDS_WAITED:-0} + 1))
  ((SECONDS_WAITED < HEALTH_WAIT_S)) || fail "$url 沒有回應：journalctl --user -u kstock-api -n 50"
  sleep 1
done
"$PYTHON" -m kstock.ops status
[[ $(loginctl show-user "$USER" --property=Linger --value) == yes ]] || printf '提醒：開機後要自動啟動，需執行一次 loginctl enable-linger\n'
printf '\n完成：%s\n' "$url"
