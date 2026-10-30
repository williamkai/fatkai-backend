"""供單元測試使用的記憶體 Redis 與 WATCH／MULTI pipeline 模擬。"""

from __future__ import annotations

from typing import Any

from redis.exceptions import WatchError


class InMemoryRedis:
    """模擬 decode_responses=True 的 Redis：字串 key／value、pipeline set／delete／execute。"""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def pipeline(self, transaction: bool = True) -> RedisPipeline:
        return RedisPipeline(self)

    async def get(self, key: str) -> str | None:
        return self._data.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self._data.pop(key, None) is not None else 0


class RedisPipeline:
    def __init__(self, store: InMemoryRedis) -> None:
        self._store = store
        self._ops: list[tuple[Any, ...]] = []
        self._watched_values: dict[str, str | None] = {}
        self._in_transaction = False

    async def __aenter__(self) -> RedisPipeline:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: Any,
    ) -> None:
        self._reset()

    async def watch(self, *keys: str) -> None:
        if self._in_transaction:
            raise RuntimeError("Cannot issue WATCH after MULTI")

        for key in keys:
            self._watched_values.setdefault(key, self._store._data.get(key))

    async def unwatch(self) -> None:
        self._watched_values.clear()

    def multi(self) -> None:
        self._in_transaction = True

    async def get(self, key: str) -> str | None:
        return self._store._data.get(key)

    async def mget(self, *keys: str) -> list[str | None]:
        return [self._store._data.get(key) for key in keys]

    def set(
        self,
        key: str,
        value: str,
        ex: int | None = None,
    ) -> RedisPipeline:
        self._ops.append(("set", key, value, ex))
        return self

    def delete(self, *keys: str) -> RedisPipeline:
        for key in keys:
            self._ops.append(("delete", key))
        return self

    async def execute(self) -> list[Any]:
        try:
            self._raise_if_watched_keys_changed()

            results: list[Any] = []

            for op in self._ops:
                operation = op[0]

                if operation == "set":
                    _, key, value, _ex = op
                    self._store._data[key] = value
                    results.append(True)
                    continue

                if operation == "delete":
                    _, key = op
                    deleted = self._store._data.pop(key, None) is not None
                    results.append(int(deleted))
                    continue

                raise AssertionError(f"Unsupported Redis pipeline operation: {operation}")

            return results
        finally:
            self._reset()

    def _raise_if_watched_keys_changed(self) -> None:
        for key, watched_value in self._watched_values.items():
            if self._store._data.get(key) != watched_value:
                raise WatchError("Watched variable changed")

    def _reset(self) -> None:
        self._ops.clear()
        self._watched_values.clear()
        self._in_transaction = False
