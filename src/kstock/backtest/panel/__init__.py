"""資料面板：正本 → 「交易日 × 標的」矩陣。全服務共用一份，依 `data_version` 重建，不落檔。"""

from kstock.backtest.panel.build import PanelError, StalePanel, load_panel
from kstock.backtest.panel.model import Panel
from kstock.backtest.panel.view import View

__all__ = ["Panel", "PanelError", "StalePanel", "View", "load_panel"]
