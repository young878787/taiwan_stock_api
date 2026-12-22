import pandas as pd
import pytest




def test_slice_top_symbols(tmp_path):
    """slice_top_symbols：固定 code 序（依 instrument 排序切前 N 檔，OTC < TSE），正式口徑。"""
    from qlab.dataset.export_h5 import slice_top_symbols

    src = tmp_path / "daily_pv.h5"
    idx = pd.MultiIndex.from_product(
        [pd.to_datetime(["2024-01-02", "2024-01-03"]), ["TSE2330", "OTC1234", "TSE0050", "OTC5678"]],
        names=["datetime", "instrument"],
    )
    df = pd.DataFrame(
        {"$open": 1.0, "$close": 1.0, "$high": 1.0, "$low": 1.0, "$volume": 1000.0, "$factor": 1.0}, index=idx
    )
    df.to_hdf(src, key="data")

    rep = slice_top_symbols(src=src, n=2, output_dir=tmp_path / "out")
    assert rep.n_symbols == 2 and rep.path.exists() and (rep.path.parent / "README.md").exists()
    out = pd.read_hdf(rep.path, key="data")
    got = sorted(out.index.get_level_values("instrument").unique())
    assert got == ["OTC1234", "OTC5678"]  # 排序前 2 檔（OTC1234 < OTC5678 < TSE…）
    assert len(out) == 4  # 2 檔 × 2 日


def test_slice_top_symbols_missing_src(tmp_path):
    from qlab.dataset.export_h5 import slice_top_symbols

    with pytest.raises(FileNotFoundError):
        slice_top_symbols(src=tmp_path / "nope.h5", n=100, output_dir=tmp_path / "out")


def test_build_rdagent_env_guidance_and_universe(test_settings, tmp_path):
    """--guidance short 注入假設生成類別覆寫；--universe tw100 需 tw100 資料集存在。"""
    from qlab.agent.rdagent_runner import build_rdagent_env

    env = build_rdagent_env(test_settings, universe="full", guidance="short")
    assert env["QLIB_FACTOR_HYPOTHESIS_GEN"] == "qlab.agent.short_factor_proposal.GuidedShortFactorHypothesisGen"
    # 無引導時不應注入
    env_plain = build_rdagent_env(test_settings, universe="full", guidance="none")
    assert "QLIB_FACTOR_HYPOTHESIS_GEN" not in env_plain

    # tw100 資料集不存在 → 明確報錯（先跑 export-tw100）
    with pytest.raises(FileNotFoundError):
        build_rdagent_env(test_settings, universe="tw100", guidance="short")

    # tw100 資料集存在 → DEBUG 目錄指到執行副本（_exec，防 LLM 因子碼寫穿 symlink 毀源檔）
    qlab_data = tmp_path / "data" / "qlab"
    (qlab_data / "factor_source_data_tw").mkdir(parents=True)  # 需與 debug 目錄並存
    (qlab_data / "factor_source_data_tw" / "daily_pv.h5").write_bytes(b"x")
    tw100 = qlab_data / "factor_source_data_tw100"
    tw100.mkdir(parents=True)
    (tw100 / "daily_pv.h5").write_bytes(b"x")
    env_tw = build_rdagent_env(test_settings, universe="tw100", guidance="none")
    assert env_tw["FACTOR_COSTEER_DATA_FOLDER_DEBUG"].endswith("factor_source_data_tw100_exec")
    # 執行副本必須實體存在（RD-Agent 的 get_data_folder_intro 依此判斷跳過內建資料生成）
    assert (tw100.parent / "factor_source_data_tw100_exec" / "daily_pv.h5").exists()


def test_build_rdagent_env_mcap100(test_settings):
    """--universe mcap100：DEBUG 指到市值聯集資料集的執行副本；缺資料集時指名要先匯出。"""
    from qlab.agent.rdagent_runner import build_rdagent_env

    qlab_data = test_settings.data_dir / "qlab"
    (qlab_data / "factor_source_data_tw").mkdir(parents=True)
    (qlab_data / "factor_source_data_tw" / "daily_pv.h5").write_bytes(b"x")
    with pytest.raises(FileNotFoundError, match="export-mcap100"):
        build_rdagent_env(test_settings, universe="mcap100")

    mcap = qlab_data / "factor_source_data_mcap100"
    mcap.mkdir()
    (mcap / "daily_pv.h5").write_bytes(b"x")
    env = build_rdagent_env(test_settings, universe="mcap100")
    assert env["FACTOR_COSTEER_DATA_FOLDER_DEBUG"].endswith("factor_source_data_mcap100_exec")


def test_short_factor_proposal_guidance_injection():
    """做空引導應附加在 hypothesis_specification 與 RAG，並硬排 volume_change_5d 反向。"""
    from qlab.agent.short_factor_proposal import GuidedShortFactorHypothesisGen

    gen = GuidedShortFactorHypothesisGen(None)  # prepare_context 不用 scen，None 即可
    context, ok = gen.prepare_context(type("T", (), {"hist": []})())
    assert ok
    assert "SHORT-SELLING" in context["hypothesis_specification"]
    assert "volume_change_5d" in context["hypothesis_specification"]
    assert "FORBIDDEN" in context["hypothesis_specification"]
    assert "SHORT-selling" in context["RAG"]


def test_rdagent_env_dotted_paths_importable(monkeypatch, test_settings):
    """RD-Agent 於執行期以點分字串動態匯入 BACKEND 與假設生成類別。

    pytest 其他測試只比對字串相等；搬動模組後字串若指向不存在的類別，要真的跑 rdagent 才會壞。
    這裡把兩個字串解析成真實類別，搬檔漏改時在離線測試就失敗。
    """
    import dataclasses
    import importlib

    from qlab.agent.rdagent_runner import build_rdagent_env

    monkeypatch.delenv("KSTOCK_RDA_INSTRUCTOR_BACKEND", raising=False)
    st = dataclasses.replace(test_settings, openrouter_api_key="or-test")
    env = build_rdagent_env(st, universe="full", guidance="short")

    for key in ("BACKEND", "QLIB_FACTOR_HYPOTHESIS_GEN"):
        module_path, _, cls_name = env[key].rpartition(".")
        cls = getattr(importlib.import_module(module_path), cls_name)
        assert isinstance(cls, type), f"{key}={env[key]} 未解析到類別"


def _patch_runner(monkeypatch, test_settings, run):
    """隔離 run_rdagent：不找真的 rdagent、不讀環境、工作區落在 tmp。"""
    import qlab.agent.rdagent_runner as rr

    monkeypatch.setattr(rr.shutil, "which", lambda _name: "/usr/bin/rdagent")
    monkeypatch.setattr(rr, "build_rdagent_env", lambda **_kw: {})
    monkeypatch.setattr(rr, "settings", test_settings)
    monkeypatch.setattr(rr.subprocess, "run", run)
    return rr


def test_run_rdagent_passes_timeout(monkeypatch, test_settings, tmp_path):
    """timeout 預設 None（不設限，維持原行為）；指定時原樣傳給 subprocess.run。"""
    import subprocess

    seen = []

    def fake_run(cmd, **kw):
        seen.append(kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0)

    rr = _patch_runner(monkeypatch, test_settings, fake_run)
    assert rr.run_rdagent(["fin_factor"], cwd=tmp_path) == 0
    assert rr.run_rdagent(["fin_factor"], cwd=tmp_path, timeout=12.5) == 0
    assert seen == [None, 12.5]


def test_run_rdagent_timeout_raises_clear_error(monkeypatch, test_settings, tmp_path):
    import subprocess

    import pytest

    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    rr = _patch_runner(monkeypatch, test_settings, fake_run)
    with pytest.raises(RuntimeError, match="超過 3.0 秒"):
        rr.run_rdagent(["fin_factor"], cwd=tmp_path, timeout=3.0)


def test_cli_rdagent_timeout_option(monkeypatch):
    """CLI --timeout 轉成 float 傳給 run_rdagent；未指定為 None。"""
    import qlab.agent.rdagent_runner as rr
    from qlab.__main__ import main

    calls = []
    monkeypatch.setattr(rr, "run_rdagent", lambda args, **kw: calls.append((args, kw)) or 0)
    assert main(["rdagent", "--timeout", "7200", "fin_factor"]) == 0
    assert main(["rdagent", "fin_factor"]) == 0
    assert calls[0][0] == ["fin_factor"] and calls[0][1]["timeout"] == 7200.0
    assert calls[1][1]["timeout"] is None
