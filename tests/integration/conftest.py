# tests/integration/conftest.py
from __future__ import annotations

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def isolate_db_schema() -> None:
    """
    僅在 MODE=testing 時啟用 integration 測試。

    資料庫建表/清表（create_all/drop_all）會放在測試函式內，
    避免 async fixture 與 function loop 之間造成 asyncpg 的不同 loop 綁定問題。
    """

    if settings.MODE != "testing":
        pytest.skip("integration test 僅在 testing MODE 下執行，避免誤刪非測試資料庫。")


