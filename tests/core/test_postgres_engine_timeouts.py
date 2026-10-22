"""app engine 連線層級逾時設定的單元測試（不連 DB）。"""

import importlib.util
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import create_async_engine as real_create_async_engine

import app.database.postgres as postgres_module


@pytest.mark.unit
def test_engine_given_module_load_will_pass_lock_and_statement_timeout_connect_args(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_create_async_engine(*args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real_create_async_engine(*args, **kwargs)

    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", fake_create_async_engine)
    # 以獨立模組名稱載入一份副本，避免覆蓋全域 engine
    spec = importlib.util.spec_from_file_location("_postgres_engine_copy", postgres_module.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert captured["connect_args"] == {"server_settings": {"lock_timeout": "10000", "statement_timeout": "60000"}}
