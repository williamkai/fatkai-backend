# 部署腳本測試

這份測試在本機暫存目錄執行 `deploy/scripts/deploy.sh`，以假 `docker` 指令接收呼叫、回傳成功或指定失敗。它不連 GHCR、不啟動容器，也不需要提供真正的 token。

## 怎麼執行

在後端專案根目錄使用既有 uv 環境與 `.env.test`，執行：

```bash
make test-only f=tests/deploy/test_deploy_script_runtime.py
```

確認所有案例均通過且命令結束碼為 0。測試刻意模擬的部署失敗也應顯示通過，因為 assertion 要驗的就是正確失敗處理。

| 案例 | 固定的契約 |
|---|---|
| 成功，未啟用 Worker | 核心部署前先完成備份、略過 Worker、最後 prune |
| 成功，啟用 Worker | 核心部署前先完成備份；核心 up 清空 profiles，再單獨 pull／up Worker |
| login／backend pull／核心 up／Nginx restart 失敗（4 個） | 非零結束碼、收集 backend 日誌、不顯示成功、不執行 prune |
| Worker pull／up 失敗（2 個） | 提示警告、收集 Worker 日誌，API 部署仍成功 |
| 部署前備份失敗 | 非零結束碼、顯示備份失敗、不執行核心 up 或 prune |
| 備份容器停止 | 非零結束碼、提示容器未執行、不執行備份或核心 up |
| 首次部署，沒有備份容器 | 提示首次部署、略過備份、繼續核心 up 並成功結束 |

成功案例另驗 token 只由 login stdin 傳入、未出現在 argv／輸出／部署日誌，以及舊 `deploy.log` 輪替成 `.1`。失敗案例也檢查輸出與日誌沒有假 token。

## 測試如何隔離

- 複製版本庫的腳本，只把固定 `PROJECT_DIR` 改成案例自己的暫存目錄。
- 把測試產生的假 `docker` 放到 PATH 最前面；所有 login／compose／prune 都由它接收。
- token 是測試自帶的假字串；呼叫紀錄只存 stdin 是否符合預期，沒有存 token。
- 不繼承使用者的部署環境變數；檔案、輪替日誌與呼叫紀錄都在暫存目錄。

若腳本的 `PROJECT_DIR` 宣告方式改了，測試會在執行前失敗。更新測試的替換錨點時，仍須確認其餘腳本內容保持原樣。

## 靜態檢查與實際部署的界線

現有 workflow permissions、secret 輸出與 token 傳遞等靜態檢查，可另跑：

```bash
make test-only f=tests/deploy/test_deploy_pipeline_static.py
```

完整 `make test` 也包含這兩個檔案。fake Docker 通過表示腳本的指令順序、分支和錯誤處理符合預期；實際 GHCR 權限、Compose healthcheck、主機掛載與真模型輸出，仍由部署與環境驗收確認。
