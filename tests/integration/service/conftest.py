# tests/integration/service/conftest.py
"""
Service 層整合測試（本目錄）

- 會繼承上層 `tests/integration/conftest.py`：僅在 `MODE=testing` 時執行整合測試。
- 與 `tests/services/`（mock DB）的差異：此處使用 **真實 AsyncSession + 真實 Repository + 真實 Service**，
  驗證 SQL／交易與服務編排在真實資料庫上的行為；**不經過 HTTP**（與 `tests/integration/api/` 不同）。

撰寫時可參考：
- `tests/integration/api/*.py`：建表／清表／種子與 `AsyncSessionLocal` 用法
（注意專案註解：async fixture 與 loop 的取捨）。
- `tests/utility/factory.py`：建立模型預設（需隨 domain 擴充）。
- `.ai/memory/testing_rules.md`：測試分層與 DB 隔離原則。

若規範要求「測試內不 commit、僅 flush」，
請以 **巢狀交易 rollback** 或 **測試後清資料** 與現有 API 整合測試的「整庫 drop」擇一並寫清楚，避免混用。
"""
