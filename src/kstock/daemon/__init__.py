"""常駐採集服務（設計文件 D10）：`python -m kstock.daemon`。

模組分工：`jobspec`（契約工作表）→ `scheduler`（何時該跑、順序、連鎖、補跑）→ `worker`（執行與狀態轉移）
→ `service`（asyncio 主迴圈、鎖、心跳、告警、停機）。`runstore` 是 `ops.sqlite3` 的 job_run 與維運狀態，
`status` 是 API 與 `kstock.ops` 共用的唯讀快照。
"""
