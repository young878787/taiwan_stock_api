"""回測紀錄（`app.backtest_runs`、`app.backtest_trades`）：同一張表也是回測服務的佇列。

- `UserRuns`：一位使用者的紀錄，SQL 都帶 `user_id`，別人的等同不存在。只由 API 使用。
- `RunQueue`：跨使用者的認領與結案，只由回測服務使用。全服務同時只有一件 running。

狀態：queued → running → done／failed／cancelled；queued 可直接 cancelled。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from psycopg import Connection

from kstock.config.settings import Settings
from kstock.db import Database, open_database
from kstock.userstate.backtests import legacy
from kstock.userstate.contract import dump_json

TAIPEI = ZoneInfo("Asia/Taipei")
MAX_WAITING = 5  # 每人排隊與執行中的件數
KEEP = 200  # 每人保存的紀錄數，釘選的不算也不清
ENGINE = 2
_ACTIVE = ("queued", "running")
_CLAIM_LOCK = 0x6B62746C  # 「kbtl」：認領互斥，確保全服務只有一件 running
_COLUMNS = (
    "job_id, engine, kind, state, name, pinned, spec, data_version, request_id, submitted_at, started_at, finished_at, "
    "progress, summary, error, seq"
)


class TooManyRuns(RuntimeError):
    """排隊中的工作已達上限。"""


class RunActive(RuntimeError):
    """工作的狀態不允許這個操作；訊息可直接給使用者看。"""


@dataclass(frozen=True)
class ClaimedRun:
    job_id: str
    user_id: str
    kind: str
    spec: dict[str, Any]
    request_id: str | None


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone(TAIPEI).isoformat(timespec="seconds") if moment else None


def _document(row: Mapping[str, Any]) -> dict[str, Any]:
    """清單與單筆共用的欄位；第一版的紀錄在這裡轉成第二版格式。"""
    old = row["engine"] < ENGINE
    return {
        "job_id": str(row["job_id"]),
        "kind": row["kind"],
        "state": row["state"],
        "name": row["name"],
        "legacy": old,
        "pinned": row["pinned"],
        "submitted_at": _iso(row["submitted_at"]),
        "started_at": _iso(row["started_at"]),
        "finished_at": _iso(row["finished_at"]),
        "request_id": row["request_id"],
        "data_version": row["data_version"],
        "progress": row["progress"] if row["state"] == "running" else None,
        "spec": legacy.to_spec(row["spec"]) if old else row["spec"],
        "error": row["error"],
        "summary": legacy.to_summary(row["result"]) if old else row["summary"],
    }


class UserRuns:
    def __init__(self, database: Database, user_id: str, now: datetime) -> None:
        self._database, self._user, self._now = database, user_id, now

    def submit(
        self, kind: str, spec: Mapping[str, Any], *, name: str, spec_hash: str, data_version: str, request_id: str | None
    ) -> tuple[str, bool]:
        """回傳（job_id, 是否新建）。同樣的設定與資料版本已有結果或正在跑時，直接給那一件。"""
        with self._database.transaction() as conn:
            # 同一人的送件排隊處理：上限與去重才不會被同時送出的請求繞過
            conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (self._user,))
            same = conn.execute(
                "SELECT job_id FROM app.backtest_runs WHERE user_id = %s AND engine = %s AND kind = %s AND spec_hash = %s "
                "AND data_version = %s AND state IN ('queued', 'running', 'done') ORDER BY seq DESC LIMIT 1",
                (self._user, ENGINE, kind, spec_hash, data_version),
            ).fetchone()
            if same:
                return str(same["job_id"]), False
            waiting = conn.execute(
                "SELECT count(*) AS n FROM app.backtest_runs WHERE user_id = %s AND state = ANY(%s)", (self._user, list(_ACTIVE))
            ).fetchone()
            if waiting["n"] >= MAX_WAITING:
                raise TooManyRuns(f"你已有 {MAX_WAITING} 件在排隊或執行，請等完成或取消後再送出")
            job_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO app.backtest_runs (user_id, job_id, state, spec, spec_hash, data_version, request_id, submitted_at, "
                "engine, kind, name) VALUES (%s, %s, 'queued', %s::jsonb, %s, %s, %s, %s, %s, %s, %s)",
                (self._user, job_id, dump_json(dict(spec)), spec_hash, data_version, request_id, self._now, ENGINE, kind, name),
            )
            conn.execute(
                "DELETE FROM app.backtest_runs WHERE user_id = %s AND job_id IN (SELECT job_id FROM app.backtest_runs "
                "WHERE user_id = %s AND NOT pinned AND state <> ALL(%s) ORDER BY seq DESC OFFSET %s)",
                (self._user, self._user, list(_ACTIVE), KEEP),
            )
        return job_id, True

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._database.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS}, result FROM app.backtest_runs WHERE user_id = %s AND job_id = %s", (self._user, job_id)
            ).fetchone()
            if row is None:
                return None
            ahead = None
            if row["state"] == "queued":
                ahead = conn.execute(
                    "SELECT count(*) AS n FROM app.backtest_runs WHERE state = ANY(%s) AND seq < %s", (list(_ACTIVE), row["seq"])
                ).fetchone()["n"]
        document = _document(row)
        del document["summary"]
        return {**document, "queue_position": ahead, "result": None if document["legacy"] else row["result"]}

    def list(self, *, offset: int, limit: int) -> tuple[int, list[dict[str, Any]]]:
        """（總數, 新到舊）。第一版的紀錄要從 result 取數字，第二版只讀摘要。"""
        with self._database.connection() as conn:
            total = conn.execute("SELECT count(*) AS n FROM app.backtest_runs WHERE user_id = %s", (self._user,)).fetchone()["n"]
            rows = conn.execute(
                f"SELECT {_COLUMNS}, CASE WHEN engine < %s THEN result END AS result FROM app.backtest_runs "
                "WHERE user_id = %s ORDER BY seq DESC OFFSET %s LIMIT %s",
                (ENGINE, self._user, offset, limit),
            ).fetchall()
        shown = [_document(row) for row in rows]
        for item in shown:
            del item["request_id"], item["started_at"]
        return total, shown

    def trades(self, job_id: str) -> tuple[bool, dict[str, list] | None]:
        """（工作存在, 欄式交易明細）；還沒有明細時第二項為 None。"""
        with self._database.connection() as conn:
            row = conn.execute(
                "SELECT t.columns FROM app.backtest_runs r LEFT JOIN app.backtest_trades t USING (job_id) "
                "WHERE r.user_id = %s AND r.job_id = %s",
                (self._user, job_id),
            ).fetchone()
        return row is not None, row["columns"] if row else None

    def update(self, job_id: str, *, name: str | None = None, pinned: bool | None = None) -> bool:
        with self._database.connection() as conn:
            return bool(
                conn.execute(
                    "UPDATE app.backtest_runs SET name = coalesce(%s, name), pinned = coalesce(%s, pinned) "
                    "WHERE user_id = %s AND job_id = %s",
                    (name, pinned, self._user, job_id),
                ).rowcount
            )

    def _state(self, conn: Connection, job_id: str) -> str | None:
        row = conn.execute(
            "SELECT state FROM app.backtest_runs WHERE user_id = %s AND job_id = %s FOR UPDATE", (self._user, job_id)
        ).fetchone()
        return row["state"] if row else None

    def cancel(self, job_id: str) -> bool:
        """排隊中的立即取消；執行中的由回測服務在下一個檢查點停下。"""
        with self._database.transaction() as conn:
            state = self._state(conn, job_id)
            if state is None:
                return False
            if state == "queued":
                conn.execute(
                    "UPDATE app.backtest_runs SET state = 'cancelled', finished_at = %s WHERE job_id = %s", (self._now, job_id)
                )
            elif state == "running":
                conn.execute("UPDATE app.backtest_runs SET cancel_requested = true WHERE job_id = %s", (job_id,))
            else:
                raise RunActive("這件工作已經結束，不能取消")
        return True

    def delete(self, job_id: str) -> bool:
        with self._database.transaction() as conn:
            state = self._state(conn, job_id)
            if state in _ACTIVE:
                raise RunActive("排隊或執行中的工作要先取消才能刪除")
            if state is not None:
                conn.execute("DELETE FROM app.backtest_runs WHERE job_id = %s", (job_id,))
        return state is not None


class RunQueue:
    """回測服務用的跨使用者操作。結案只認 running：已被刪除或回收的工作，晚到的結果直接丟棄。"""

    def __init__(self, settings: Settings, clock) -> None:
        self._settings, self._clock = settings, clock

    @property
    def _database(self) -> Database:
        return open_database(self._settings)

    def recover(self, error_type: str, message: str) -> int:
        """服務啟動或停止時：執行到一半的標為失敗；排隊中的第一版工作沒有程式可以跑，一併標為失敗。"""
        error = dump_json({"error_type": error_type, "message": message})
        with self._database.connection() as conn:
            return conn.execute(
                "UPDATE app.backtest_runs SET state = 'failed', finished_at = %s, error = %s::jsonb "
                "WHERE state = 'running' OR (state = 'queued' AND engine < %s)",
                (self._clock(), error, ENGINE),
            ).rowcount

    def claim(self) -> ClaimedRun | None:
        """認領最早排隊的一件；已有人在執行時不認領。"""
        with self._database.transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_CLAIM_LOCK,))
            row = conn.execute(
                "UPDATE app.backtest_runs SET state = 'running', started_at = %s, cancel_requested = false WHERE job_id = ("
                "SELECT job_id FROM app.backtest_runs WHERE state = 'queued' AND engine = %s AND NOT EXISTS ("
                "SELECT 1 FROM app.backtest_runs WHERE state = 'running') ORDER BY seq LIMIT 1) "
                "RETURNING job_id, user_id, kind, spec, request_id",
                (self._clock(), ENGINE),
            ).fetchone()
        if row is None:
            return None
        return ClaimedRun(str(row["job_id"]), str(row["user_id"]), row["kind"], row["spec"], row["request_id"])

    def report(self, job_id: str, progress: Mapping[str, Any] | None) -> bool:
        """更新進度；回傳是否該停下（要求取消，或紀錄已不在）。"""
        with self._database.connection() as conn:
            row = conn.execute(
                "UPDATE app.backtest_runs SET progress = %s::jsonb WHERE job_id = %s AND state = 'running' RETURNING cancel_requested",
                (dump_json(dict(progress)) if progress else None, job_id),
            ).fetchone()
        return row is None or row["cancel_requested"]

    def earlier_holdouts(self, run: ClaimedRun, holdout: Mapping[str, str]) -> int:
        """同一人先前有幾次最佳化看過重疊的保留期（同一個宇宙）；已刪除的紀錄不算。"""
        with self._database.connection() as conn:
            return conn.execute(
                "SELECT count(*) AS n FROM app.backtest_runs WHERE user_id = %s AND job_id <> %s AND kind = 'optimization' "
                "AND spec #> '{base,universe}' = %s::jsonb AND result #>> '{best,holdout}' IS NOT NULL "
                "AND result #>> '{periods,holdout,start}' <= %s AND result #>> '{periods,holdout,end}' >= %s",
                (run.user_id, run.job_id, dump_json(run.spec["base"]["universe"]), holdout["end"], holdout["start"]),
            ).fetchone()["n"]

    def finish(
        self,
        job_id: str,
        state: str,
        *,
        result: Mapping[str, Any] | None = None,
        summary: Mapping[str, Any] | None = None,
        trades: Mapping[str, list] | None = None,
        data_version: str | None = None,
        error: Mapping[str, str] | None = None,
    ) -> bool:
        def packed(value: Mapping[str, Any] | None) -> str | None:
            return None if value is None else dump_json(dict(value))

        with self._database.transaction() as conn:
            changed = conn.execute(
                "UPDATE app.backtest_runs SET state = %s, finished_at = %s, progress = NULL, result = %s::jsonb, summary = %s::jsonb, "
                "error = %s::jsonb, data_version = coalesce(%s, data_version) WHERE job_id = %s AND state = 'running'",
                (state, self._clock(), packed(result), packed(summary), packed(error), data_version, job_id),
            ).rowcount
            if changed and trades is not None:
                total = len(next(iter(trades.values()), []))
                conn.execute(
                    "INSERT INTO app.backtest_trades (job_id, total, columns) VALUES (%s, %s, %s::json)", (job_id, total, packed(trades))
                )
        return bool(changed)
