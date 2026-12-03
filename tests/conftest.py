# -*- coding: utf-8 -*-
"""测试环境：在导入 dcnews 之前把数据目录指向临时目录。"""
import os
import tempfile
from pathlib import Path

import pytest

_TEST_HOME = tempfile.mkdtemp(prefix="dcnews-pytest-")
os.environ["DCNEW_HOME"] = _TEST_HOME

from dcnews import config, db  # noqa: E402


@pytest.fixture()
def dotenv_file(monkeypatch):
    """Use an isolated .env for settings and mocked requests."""
    with tempfile.TemporaryDirectory(prefix="dcnews-dotenv-test-") as home:
        monkeypatch.setattr(config, "HOME", home)
        yield Path(home) / ".env"


@pytest.fixture()
def fresh_db():
    """每个用例一个全新的空库。"""
    db.reset_conn()
    for suffix in ("", "-wal", "-shm"):
        path = config.DB_PATH + suffix
        try:
            os.remove(path)
        except OSError:
            pass
    db.init_db()
    yield db
    db.reset_conn()
