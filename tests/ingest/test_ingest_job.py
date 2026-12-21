"""工作介面：暫值／最終值狀態的轉移、狀態檔往返、現場保存不覆蓋。"""

from __future__ import annotations

import gzip
from datetime import date

import pytest

from kstock.adapters.official import RawResponse
from kstock.ingest.job import IngestState, save_payload

D1, D2 = date(2026, 12, 21), date(2026, 12, 22)


def test_state_round_trip_and_default(test_settings):
    assert IngestState.load(test_settings) == IngestState()
    IngestState(D2, D1).save(test_settings)
    assert IngestState.load(test_settings) == IngestState(D2, D1)
    IngestState(None, D2).save(test_settings)
    assert IngestState.load(test_settings) == IngestState(None, D2)


def test_final_clears_provisional_only_when_covered():
    state = IngestState().with_provisional(D2)
    assert state.with_final(D1) == IngestState(D2, D1)  # 補跑前一日不影響今天的暫值
    assert state.with_final(D2) == IngestState(None, D2)
    assert state.with_final(D2).with_final(D1).final_through == D2  # 不倒退


def test_provisional_cannot_replace_final():
    with pytest.raises(ValueError):
        IngestState(None, D2).with_provisional(D2)


def test_save_payload_keeps_every_response(test_settings):
    raw = RawResponse("twse", "MI_INDEX", "https://example.invalid", {}, b'{"a":1}')
    first, second = (save_payload(test_settings, "run-1", raw) for _ in range(2))
    assert first.name == "twse-MI_INDEX.json.gz" and second != first
    assert gzip.decompress(first.read_bytes()) == raw.body
