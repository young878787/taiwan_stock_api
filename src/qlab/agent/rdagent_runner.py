"""以共用 .env 驅動 RD-Agent CLI。

RD-Agent 的量化情境（RD-Agent(Q)）會在 Docker 容器中跑 Qlib 回測，
執行前需確認本機 Docker 可用（`docker info`）。金鑰由 kstock Settings
從專案根目錄 .env 讀取後注入子行程環境，不需另外設定。

常用應用：
    uv run python -m qlab rdagent fin_factor   # 財報因子自動演化
    uv run python -m qlab rdagent quant        # 完整量化研究迴圈（需 Docker）
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from kstock.config.settings import Settings, settings


def _force_set(env: dict[str, str], key: str, value: str) -> None:
    """等同 setdefault，但既有的「空字串」也會被覆寫（.env 常見 OPENAI_API_KEY= 空值）。"""
    if not env.get(key):
        env[key] = value


def _prepare_exec_copy(src_dir: Path) -> Path:
    """建立執行用資料副本（``<原名>_exec``）。

    RD-Agent 會把 DEBUG 資料夾內的檔案以 **symlink** link 進因子工作區，
    LLM 生成的因子碼一旦寫入 ``daily_pv.h5`` 就會穿透連結覆寫源檔
    （2026-08-31 實際發生：候選因子碼過濾宇宙後 to_hdf 回寫，毀了 tw100）。
    讓 RD-Agent 只拿到副本，源檔即免疫。每次啟動重新複製（成本僅數 MB）。
    """
    exec_dir = src_dir.parent / f"{src_dir.name}_exec"
    exec_dir.mkdir(parents=True, exist_ok=True)
    for name in ("daily_pv.h5", "README.md"):
        src = src_dir / name
        if src.exists():
            shutil.copy2(src, exec_dir / name)
    return exec_dir


def build_rdagent_env(
    s: Settings | None = None,
    universe: str = "full",
    guidance: str = "none",
) -> dict[str, str]:
    """把共用 .env 的金鑰映射成 RD-Agent/LLM 期望的環境變數。

    支援三種後端（擇一即可，優先序：OpenRouter > DeepSeek > OpenAI）：
    OpenRouter 走 OpenAI 相容介面（OPENAI_API_BASE 指向 openrouter.ai/api/v1）。
    """
    st = s or settings
    env = dict(os.environ)
    if st.openai_api_key:
        _force_set(env, "OPENAI_API_KEY", st.openai_api_key)
    if st.deepseek_api_key:
        _force_set(env, "DEEPSEEK_API_KEY", st.deepseek_api_key)
        # RD-Agent 相容 OpenAI 介面，DeepSeek 走 OpenAI 相容端點
        _force_set(env, "OPENAI_API_BASE", st.deepseek_base_url)
        _force_set(env, "CHAT_MODEL", "deepseek-chat")
    if st.openrouter_api_key:
        # OpenRouter：OpenAI 相容，金鑰同時用 OPENROUTER_API_KEY 傳遞（部分模型需要）
        _force_set(env, "OPENROUTER_API_KEY", st.openrouter_api_key)
        _force_set(env, "OPENAI_API_BASE", st.openrouter_base_url)
        _force_set(env, "OPENAI_API_KEY", st.openrouter_api_key)
        # LiteLLM 需 "openai/" 前綴才會用自訂 api_base（OpenRouter 是 OpenAI 相容端點）
        model = st.openrouter_model
        _force_set(env, "CHAT_MODEL", model if model.startswith("openai/") else f"openai/{model}")
        # OpenRouter 模型（尤其 :free）多不支援 response schema（結構化輸出）→ 關閉
        _force_set(env, "ENABLE_RESPONSE_SCHEMA", "false")
        # 部分模型把 <think>...</think> 混進 content，開啟清理
        _force_set(env, "REASONING_THINK_RM", "true")
        # :free 模型有嚴格限流，放寬重試
        _force_set(env, "MAX_RETRY", "20")
        _force_set(env, "RETRY_WAIT_SECONDS", "5")
        # 結構化輸出改走 instructor（MD_JSON：schema 進 prompt + pydantic 驗證失敗帶錯重試），
        # 繞過 OpenRouter 免費模型不支援 response_format 的限制。設 KSTOCK_RDA_INSTRUCTOR_BACKEND=0 可關閉。
        if env.get("KSTOCK_RDA_INSTRUCTOR_BACKEND", "1").lower() not in ("0", "false", "no"):
            _force_set(env, "BACKEND", "qlab.agent.rdagent_instructor.InstructorLiteLLMBackend")
        # fin_factor 的因子程式碼以 `conda run -n <CONDA_DEFAULT_ENV>` 執行（RD-Agent 0.8.0 必填）。
        # 優先使用 RD-Agent 自動建立的 `rdagent4qlib`（含 pandas/numpy/scipy/tables/qlib 完整堆疊，
        # CondaConf 解析 bin_path 也最可靠）；`rdagent` 僅當它不存在、或使用者明確指定時才用。
        # 偵測到家目錄的 Miniconda 時自動注入 env 名稱與 PATH（quant 情境走 Docker，不受影響）。
        conda_bin = Path.home() / "miniconda3" / "bin"
        envs_bin = Path.home() / "miniconda3" / "envs"
        if (conda_bin / "conda").exists():
            if not env.get("CONDA_DEFAULT_ENV"):
                default_env = "rdagent4qlib" if (envs_bin / "rdagent4qlib" / "bin").exists() else "rdagent"
                env["CONDA_DEFAULT_ENV"] = default_env
            if str(conda_bin) not in env.get("PATH", ""):
                env["PATH"] = f"{conda_bin}:{env.get('PATH', '')}"
            # 因子執行用 `FACTOR_CoSTEER_SETTINGS.python_bin`（預設 `python`，靠子進程 PATH 解析）。
            # 若解析到系統 python 會缺 pandas → ModuleNotFound。直接指到 conda env 的 python 絕對路徑根治。
            env_py = envs_bin / "rdagent4qlib" / "bin" / "python"
            if not env.get("FACTOR_COSTEER_PYTHON_BIN"):
                if env_py.exists():
                    env["FACTOR_COSTEER_PYTHON_BIN"] = str(env_py)
                elif (envs_bin / "rdagent" / "bin" / "python").exists():
                    env["FACTOR_COSTEER_PYTHON_BIN"] = str(envs_bin / "rdagent" / "bin" / "python")
        # OpenRouter 無 embedding 端點（DeepSeek 亦無）：embedding 預設改走本地
        # 字元 n-gram 向量（僅用於因子去重相似度）。有真 OpenAI 金鑰時可設 openai。
        _force_set(env, "KSTOCK_EMBEDDING_PROVIDER", env.get("KSTOCK_EMBEDDING_PROVIDER") or "local")
        # 保險：RD-Agent 的 CondaConf.change_bin_path 在物件建構時跑 `conda run -n <env> env`
        # 解析 bin_path，若 conda env 尚未建立（首次 prepare 的 race）會得到空值，
        # 導致 qrun/python「沒有那個文件或目錄」。預先注入兩個 env 的 bin 路徑作為 fallback。
        envs_bin = Path.home() / "miniconda3" / "envs"
        if (envs_bin / "rdagent" / "bin").exists() and not env.get("BIN_PATH"):
            parts = [str(envs_bin / name / "bin") for name in ("rdagent", "rdagent4qlib")]
            _force_set(env, "BIN_PATH", ":".join(parts))
    # fin_factor 因子資料指到台股版（若已用 `qlab export-h5` 產生），
    # 取代 RD-Agent 預設的 qlib 中國 A 股。兩個資料目錄都存在時
    # RD-Agent 會跳過內建資料生成（見 get_data_folder_intro）。
    tw_source = Path(st.data_dir) / "qlab" / "factor_source_data_tw"
    tw_debug = Path(st.data_dir) / "qlab" / "factor_source_data_tw_debug"
    tw100 = Path(st.data_dir) / "qlab" / "factor_source_data_tw100"
    mcap100 = Path(st.data_dir) / "qlab" / "factor_source_data_mcap100"
    # 演化宇宙選擇（不依賴 LLM 供應商）：fin_factor 因子執行固定用
    # data_folder_debug（RD-Agent FIXME 行為），因此「演化宇宙」實際由 DEBUG
    # 目錄決定 → tw100 模式把 DEBUG 指到代碼前 100 檔。tw100 語意等同
    # UniverseSpec.code_first_n(100) 的別名（與回測 --top-symbols 100 口徑一致，
    # 見 qlab.universe）。tw100 是舊口徑；建議用 mcap100（市值前 100 的期間聯集，
    # 只限定資料範圍，評估時仍須套逐日名單：backtest --mcap-top-n 100）。
    debug_dir = tw_debug
    if universe == "tw100":
        if not (tw100 / "daily_pv.h5").exists():
            raise FileNotFoundError(
                f"找不到 {tw100 / 'daily_pv.h5'}；先跑 `uv run python -m qlab export-tw100`"
            )
        debug_dir = tw100
    elif universe == "mcap100":
        if not (mcap100 / "daily_pv.h5").exists():
            raise FileNotFoundError(
                f"找不到 {mcap100 / 'daily_pv.h5'}；先跑 `uv run python -m qlab export-mcap100`"
            )
        debug_dir = mcap100
    elif universe == "debug":
        debug_dir = tw_debug
    if (tw_source / "daily_pv.h5").exists() and (debug_dir / "daily_pv.h5").exists():
        _force_set(env, "FACTOR_COSTEER_DATA_FOLDER", str(tw_source))
        _force_set(env, "FACTOR_COSTEER_DATA_FOLDER_DEBUG", str(_prepare_exec_copy(debug_dir)))
    # 假設性引導：RD-Agent 以 QLIB_FACTOR_HYPOTHESIS_GEN 覆寫假設生成類別
    # （FactorBasePropSetting 的 env_prefix=QLIB_FACTOR_）。
    if guidance == "short":
        _force_set(env, "QLIB_FACTOR_HYPOTHESIS_GEN", "qlab.agent.short_factor_proposal.GuidedShortFactorHypothesisGen")
    # 讓 RD-Agent 產物集中在 data/qlab 下（不入版控）
    workdir = Path(st.data_dir) / "qlab" / "rdagent_workspace"
    workdir.mkdir(parents=True, exist_ok=True)
    env.setdefault("RDA_GIT_HTTP_PROXY", "")
    return env


def run_rdagent(
    args: list[str],
    cwd: Path | None = None,
    check: bool = True,
    universe: str = "full",
    guidance: str = "none",
    timeout: float | None = None,
) -> int:
    """執行 rdagent CLI，串流輸出（互動式應用需在同一終端觀察進度）。

    ``universe``：full / mcap100 / tw100 / debug（因子演化資料宇宙，見 build_rdagent_env）。
    ``mcap100`` 為市值前 100 的期間聯集（建議）；``tw100`` 為舊口徑
    ``code_first_n(100)``（與回測 ``--top-symbols 100`` 一致）。
    ``guidance``：none / short（假設性引導，見 qlab.agent.short_factor_proposal）。
    ``timeout``：秒；``None``（預設）＝不設上限（演化迴圈常跑數小時，預設不中斷以免浪費 LLM 費用）。
    逾時只會終止 rdagent 主行程，其子行程是否一併結束取決於 rdagent 本身。
    """
    rdagent = shutil.which("rdagent")
    if rdagent is None:
        raise FileNotFoundError(
            "找不到 rdagent 執行檔；請先 `uv sync --group ai`（ai 依賴群組為選配）再試。"
        )
    workdir = cwd or Path(settings.data_dir) / "qlab" / "rdagent_workspace"
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [rdagent, *args],
            env=build_rdagent_env(universe=universe, guidance=guidance),
            cwd=str(workdir),
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"rdagent {' '.join(args)} 執行超過 {timeout} 秒，已終止") from exc
    if check and proc.returncode != 0:
        raise RuntimeError(f"rdagent {' '.join(args)} 結束代碼 {proc.returncode}")
    return proc.returncode
