"""HB-12：每一條連外的路都要被擋下（用保留網域，擋不住也連不到真實主機）。"""

from __future__ import annotations

import httpx
import pytest

URL = "http://blocked.invalid/"


def test_httpx_is_blocked():
    with pytest.raises(RuntimeError, match="HB-12"):
        httpx.get(URL)
