# tests/integration/service/conftest.py
"""
Service 層整合測試（本目錄）

- 繼承 `tests/integration/conftest.py` 的 Alembic lifespan baseline 與 per-test outer transaction。
- 使用真實 AsyncSession、Repository 與 Service，驗證 SQL、loader 及交易行為，但不經 HTTP。
- 前置資料由共用 factory 或被測 Repository 建立；Service 的 commit 只會釋放測試 savepoint。
- 每個案例由 outer transaction rollback 隔離，不自行重建或清理整庫。
- 共用 harness 目前也啟動 app lifespan 並清理專用 Redis，故本目錄案例需標記 `redis`。
"""
