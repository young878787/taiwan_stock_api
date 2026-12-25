-- 回測第二版（ADR 0016）：獨立服務以這張表當佇列。第一版的紀錄 engine = 1，保留供查看，可用新引擎重跑
ALTER TABLE app.backtest_runs
    ADD COLUMN engine smallint NOT NULL DEFAULT 1,
    ADD COLUMN kind text NOT NULL DEFAULT 'backtest' CHECK (kind IN ('backtest', 'optimization')),
    ADD COLUMN name text NOT NULL DEFAULT '',
    ADD COLUMN pinned boolean NOT NULL DEFAULT false,
    ADD COLUMN cancel_requested boolean NOT NULL DEFAULT false,
    ADD COLUMN progress jsonb,
    ADD COLUMN summary jsonb;
ALTER TABLE app.backtest_runs DROP CONSTRAINT backtest_runs_state_check;
ALTER TABLE app.backtest_runs ADD CONSTRAINT backtest_runs_state_check
    CHECK (state IN ('queued', 'running', 'done', 'failed', 'cancelled'));
CREATE INDEX backtest_runs_history ON app.backtest_runs (user_id, seq DESC);
CREATE INDEX backtest_runs_waiting ON app.backtest_runs (seq) WHERE state IN ('queued', 'running');

-- 交易明細：一次回測一列，內容是欄式 JSON（整份讀寫，不逐筆查詢）
CREATE TABLE app.backtest_trades (
    job_id uuid PRIMARY KEY REFERENCES app.backtest_runs (job_id) ON DELETE CASCADE,
    total integer NOT NULL,
    columns json NOT NULL
);
