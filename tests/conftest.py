import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


REPO_ROOT: Path = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    trader_directory: TemporaryDirectory[str] = TemporaryDirectory()
    original_directory: Path = Path.cwd()

    # vnpy 在导入时选择 .vntrader 并读取配置。
    config.add_cleanup(trader_directory.cleanup)
    config.add_cleanup(lambda: os.chdir(original_directory))
    Path(trader_directory.name, ".vntrader").mkdir()
    os.chdir(trader_directory.name)

    from vnpy.trader.setting import SETTINGS

    SETTINGS["log.file"] = False
    SETTINGS["log.console"] = False
