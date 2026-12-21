"""metrics：輕量 registry 與 Prometheus 文字格式。"""

from __future__ import annotations

import threading

import pytest

from kstock.obs.metrics import MetricsRegistry


def test_counter_and_gauge_render():
    reg = MetricsRegistry()
    errors = reg.counter("error_count_total", "各分類 ERROR 筆數", ("category",))
    errors.inc(category="ingest")
    errors.inc(2, category="ingest")
    errors.inc(category="api")
    age = reg.gauge("heartbeat_age_s", "心跳距今秒數")
    age.set(12.5)
    assert reg.render() == (
        "# HELP error_count_total 各分類 ERROR 筆數\n"
        "# TYPE error_count_total counter\n"
        'error_count_total{category="api"} 1\n'
        'error_count_total{category="ingest"} 3\n'
        "# HELP heartbeat_age_s 心跳距今秒數\n"
        "# TYPE heartbeat_age_s gauge\n"
        "heartbeat_age_s 12.5\n"
    )


def test_summary_quantiles_over_window():
    reg = MetricsRegistry()
    latency = reg.summary("api_latency_ms", "延遲", ("route",), window=100, quantiles=(0.95,))
    assert latency.quantile(0.95, route="/a") is None
    for value in range(1000, 1100):
        latency.observe(value, route="/a")
    for value in range(1, 101):
        latency.observe(value, route="/a")
    assert latency.quantile(0.95, route="/a") == 95
    text = reg.render()
    assert 'api_latency_ms{route="/a",quantile="0.95"} 95\n' in text
    assert 'api_latency_ms_count{route="/a"} 200\n' in text
    assert f'api_latency_ms_sum{{route="/a"}} {sum(range(1000, 1100)) + 5050}\n' in text


def test_escaping_and_special_values():
    reg = MetricsRegistry()
    g = reg.gauge("g", 'a\\b\n"c"', ("x",))
    g.set(float("inf"), x='q"\\\n')
    g.set(float("nan"), x="n")
    text = reg.render()
    assert '# HELP g a\\\\b\\n"c"\n' in text
    assert 'g{x="q\\"\\\\\\n"} +Inf\n' in text
    assert 'g{x="n"} NaN\n' in text


def test_registration_rules():
    reg = MetricsRegistry()
    c = reg.counter("c_total", "c", ("a",))
    assert reg.counter("c_total", "c", ("a",)) is c
    with pytest.raises(ValueError):
        reg.gauge("c_total", "c", ("a",))
    with pytest.raises(ValueError):
        reg.counter("c_total", "c", ("b",))
    with pytest.raises(ValueError):
        reg.counter("bad name", "x")
    with pytest.raises(ValueError):
        reg.counter("ok", "x", ("__reserved",))
    with pytest.raises(ValueError):
        c.inc(b="1")
    with pytest.raises(ValueError):
        c.inc(-1, a="1")


def test_thread_safe_increment():
    reg = MetricsRegistry()
    c = reg.counter("n_total", "n")

    def work() -> None:
        for _ in range(2000):
            c.inc()

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert "n_total 16000\n" in reg.render()


def test_empty_registry():
    assert MetricsRegistry().render() == ""
