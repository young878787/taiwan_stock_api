"""程序內指標與 Prometheus 文字格式（D11；手寫、不加依賴）。

counter／gauge／summary；summary 以最近 `window` 筆觀測值算分位數（`_sum`／`_count` 為累計）。
`registry` 是程序共用實例；重複註冊同名同型別同標籤會回傳原物件。
"""

from __future__ import annotations

import math
import re
import threading
from collections import deque

_NAME_RE = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
_LABEL_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


def _number(value: float) -> str:
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(float(value))


def _escape(text: str, quote: bool = False) -> str:
    text = text.replace("\\", "\\\\").replace("\n", "\\n")
    return text.replace('"', '\\"') if quote else text


def _sample(name: str, labels: list[tuple[str, str]], value: float) -> str:
    inner = ",".join(f'{k}="{_escape(v, quote=True)}"' for k, v in labels)
    return f"{name}{{{inner}}} {_number(value)}" if inner else f"{name} {_number(value)}"


class _Metric:
    kind = ""

    def __init__(self, name: str, help_text: str, labelnames: tuple[str, ...], lock: threading.RLock) -> None:
        self.name, self.help_text, self.labelnames = name, help_text, labelnames
        self._lock = lock
        self._values: dict[tuple[str, ...], object] = {}

    def _key(self, labels: dict) -> tuple[str, ...]:
        if set(labels) != set(self.labelnames):
            raise ValueError(f"{self.name} 的標籤必須是 {self.labelnames}")
        return tuple(str(labels[name]) for name in self.labelnames)

    def _samples(self, labels: list[tuple[str, str]], value) -> list[str]:
        return [_sample(self.name, labels, value)]

    def render(self) -> list[str]:
        lines = [f"# HELP {self.name} {_escape(self.help_text)}", f"# TYPE {self.name} {self.kind}"]
        for key in sorted(self._values):
            lines += self._samples(list(zip(self.labelnames, key)), self._values[key])
        return lines


class Counter(_Metric):
    kind = "counter"

    def inc(self, amount: float = 1, /, **labels) -> None:
        if amount < 0:
            raise ValueError("counter 只能增加")
        key = self._key(labels)
        with self._lock:
            self._values[key] = self._values.get(key, 0) + amount


class Gauge(_Metric):
    kind = "gauge"

    def set(self, value: float, /, **labels) -> None:
        key = self._key(labels)
        with self._lock:
            self._values[key] = value

    def inc(self, amount: float = 1, /, **labels) -> None:
        key = self._key(labels)
        with self._lock:
            self._values[key] = self._values.get(key, 0) + amount


class _Window:
    def __init__(self, size: int) -> None:
        self.recent: deque[float] = deque(maxlen=size)
        self.total = 0.0
        self.count = 0

    def quantile(self, q: float) -> float:
        ordered = sorted(self.recent)
        return ordered[max(math.ceil(round(q * len(ordered), 9)) - 1, 0)]


class Summary(_Metric):
    kind = "summary"

    def __init__(self, name, help_text, labelnames, lock, window: int, quantiles: tuple[float, ...]) -> None:
        super().__init__(name, help_text, labelnames, lock)
        self.window, self.quantiles = window, quantiles

    def observe(self, value: float, /, **labels) -> None:
        key = self._key(labels)
        with self._lock:
            state = self._values.get(key) or self._values.setdefault(key, _Window(self.window))
            state.recent.append(value)
            state.total += value
            state.count += 1

    def quantile(self, q: float, /, **labels) -> float | None:
        """最近 `window` 筆的分位數（nearest-rank）；沒有觀測值時回 None。"""
        key = self._key(labels)
        with self._lock:
            state = self._values.get(key)
            return None if state is None else state.quantile(q)

    def _samples(self, labels, state: _Window) -> list[str]:
        lines = [_sample(self.name, [*labels, ("quantile", _number(q))], state.quantile(q)) for q in self.quantiles]
        return [
            *lines,
            _sample(f"{self.name}_sum", labels, state.total),
            _sample(f"{self.name}_count", labels, state.count),
        ]


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._metrics: dict[str, _Metric] = {}

    def _register(self, cls: type[_Metric], name: str, help_text: str, labelnames, **options):
        labelnames = tuple(labelnames)
        bad_label = any(
            not _LABEL_RE.fullmatch(n) or n.startswith("__") or (cls is Summary and n == "quantile")
            for n in labelnames
        )
        if not _NAME_RE.fullmatch(name) or bad_label:
            raise ValueError(f"指標或標籤名稱不合法：{name} {labelnames}")
        with self._lock:
            existing = self._metrics.get(name)
            if existing is None:
                metric = self._metrics[name] = cls(name, help_text, labelnames, self._lock, **options)
                return metric
            if type(existing) is not cls or existing.labelnames != labelnames:
                raise ValueError(f"指標 {name} 已用不同型別或標籤註冊")
            return existing

    def counter(self, name: str, help_text: str, labelnames=()) -> Counter:
        return self._register(Counter, name, help_text, labelnames)

    def gauge(self, name: str, help_text: str, labelnames=()) -> Gauge:
        return self._register(Gauge, name, help_text, labelnames)

    def summary(
        self, name: str, help_text: str, labelnames=(), window: int = 1000, quantiles=(0.5, 0.95, 0.99)
    ) -> Summary:
        return self._register(Summary, name, help_text, labelnames, window=window, quantiles=tuple(quantiles))

    def render(self) -> str:
        """`/metrics` 的回應本體（text/plain; version=0.0.4）。"""
        with self._lock:
            lines = [line for metric in self._metrics.values() for line in metric.render()]
        return "".join(f"{line}\n" for line in lines)


registry = MetricsRegistry()
