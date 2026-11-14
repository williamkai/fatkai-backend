# 環境變更驗收清單

這些項目只在對應的環境或信任邊界變動時才查核，平時不是待辦。已接受的取捨理由看 [known-design](../decisions/known-design-decisions.md)。

| 既有參照 | 觸發條件 | 查核方式 |
|---|---|---|
| Q-018 | Push 上游或 egress 信任邊界變更 | 驗 redirect／DNS 可達性；證實可繞過後再選 allowlist／egress 防護 |
| Q-030／Q-031 | 網域、CORS 或同 site 信任邊界變更 | 核對正式站 allowlist 與 Cookie／WebSocket Origin，確認不可信來源可達性 |
| Q-032／UPLOAD_DIR | 主機重建或 uploads 設定變更 | 比對 API／Nginx／Worker／backup 路徑、UID 與目錄權限 |
| Q-033／Q-034 | 監控或網路暴露變更 | 查告警／log retention 與區網 8080；正式站 Tunnel 與 CF IP 採信已確認 |
| Worker 實機 | 換模型／硬體或要承諾容量 | 沿[引擎計畫](../planning/image-transform-engine.md)記錄 AVX、單張耗時、記憶體與真模型輸出 |
| migration／備份 | 換 DB image、migration 或還原流程 | 沿[備份手冊](backup-and-restore.md)核對 recovery set 與資料相容性；RTO 已決議不設目標 |

## Shop 門市地圖設定

| 環境變數 | 意義與預設值 |
|---|---|
| `ECPAY_LOGISTICS_MERCHANT_ID` | 物流商店代號（1–10 碼數字）；非 production 未填時，C2C 使用公開測試代號 `2000933`，B2C 使用 `2000132`。production 啟用 Shop 時必須明填正式代號，不接受這兩個測試值。 |
| `ECPAY_LOGISTICS_MAP_URL` | 預設 `https://logistics-stage.ecpay.com.tw/Express/map`；production 啟用 Shop 時必須設 `https://logistics.ecpay.com.tw/Express/map`。 |
| `ECPAY_LOGISTICS_C2C` | 是否使用 C2C 子類型，預設 `true`；`false` 使用 B2C。須與商店合約一致。 |

沿用 `SERVER__BASE_URL`（預設 `http://localhost:8000`）組成 `/v1/shop/store-map/callback`；
production 啟用 Shop 時必須是公開 HTTPS 網址。沿用 `FRONTEND_URL`（預設 `http://localhost:3000`）
回到 `/shop/checkout?store_map_token=...`；無效 session 回 `store_map_error=invalid_session`。
瀏覽器必須整頁以表單 POST 開啟地圖，不可使用 iframe；本機需可從瀏覽器到達的 callback 網址。
門市選擇不建立物流訂單、不使用 CheckMacValue，也不是金流或物流憑證。

## Shop 金流設定

| 環境變數 | 意義與預設值 |
|---|---|
| `SHOP_ENABLED` | 此環境是否提供 Shop，預設 `false`；關閉時所有 Shop 路由回 `404`。 |
| `ECPAY_PAYMENT_MERCHANT_ID`、`ECPAY_PAYMENT_HASH_KEY`、`ECPAY_PAYMENT_HASH_IV` | 綠界金流商店代號與簽章金鑰。非 production 三項皆未填時使用綠界公開測試值；只填部分會在啟動時被拒絕。production 啟用 Shop 時三項都必須明填正式值，不接受測試值。 |
| `ECPAY_PAYMENT_URL` | 預設 `https://payment-stage.ecpay.com.tw/Cashier/AioCheckOut/V5`；production 啟用 Shop 時必須設 `https://payment.ecpay.com.tw/Cashier/AioCheckOut/V5`。 |

沿用 `SERVER__BASE_URL` 組成綠界伺服器通知 `/v1/shop/payments/notify` 與瀏覽器導回 `/v1/shop/payments/result`，
綠界必須能從外部連到這個網址；導回後以 `FRONTEND_URL` 回到 `/shop/orders/<訂單編號>?payment=returned`。
只有伺服器通知會改變資料。本機以 `make shop-simulate-payment trade_no=<交易編號>` 模擬通知（production 拒絕執行）。

`RATE_LIMIT__SHOP_PAYMENT_START_TIMES` 預設 `10`，`RATE_LIMIT__SHOP_PAYMENT_START_SECONDS` 預設 `60`（發起付款，以 User 計）。
`RATE_LIMIT__SHOP_PAYMENT_NOTIFY_TIMES` 預設 `300`，`RATE_LIMIT__SHOP_PAYMENT_NOTIFY_SECONDS` 預設 `60`（綠界通知與瀏覽器導回共用，以 IP 計）。

Order 建立以 User 共用跨 IP 的 Redis sliding window 限流：
`RATE_LIMIT__SHOP_STORE_MAP_TIMES` 預設 `30`，`RATE_LIMIT__SHOP_STORE_MAP_SECONDS` 預設 `60`（門市地圖 session 建立與 ECPay 回傳，以 IP 計）。`RATE_LIMIT__SHOP_ORDER_CREATE_TIMES` 預設 `5`，`RATE_LIMIT__SHOP_ORDER_CREATE_SECONDS` 預設 `60`；兩者皆須為正整數。
測試模式次數放寬至 `10000`，其餘配送與 Order 讀取不共用此額度。
