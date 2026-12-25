"""積木本體。載入這個套件就會登錄全部積木；新檔案不必在別處列名。"""

from importlib import import_module
from pkgutil import iter_modules

for _module in iter_modules(__path__):
    import_module(f"{__name__}.{_module.name}")
