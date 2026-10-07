# 全家商品 JSON 匯出

在專案根目錄獨立執行，不啟動 FastAPI，也不連接 PostgreSQL／Redis。使用既有 `httpx`，不需要新增套件或 Cookie。

首次先抓取 3 個商品：

```bash
uv run python -m scripts.export_family_foods --output /tmp/family-foods-sample.json --limit 3
```

取得指定清單內所有商品：

```bash
uv run python -m scripts.export_family_foods --output /tmp/family-foods.json --qkq-id 2
```

若在瀏覽器確認其他有效的 `QKQ_ID`，可重複傳入 `--qkq-id`，商品依 `CMNO` 去重。不要猜測或掃描 ID。尚未確認 `QKQ_ID` 意義與分頁，因此執行完成僅代表指定清單已處理，不代表涵蓋全站。

使用 `QueryFsProductListByFilter` 查詢已觀察到的每份熱量兩百大卡以下篩選：

```bash
uv run python -m scripts.export_family_foods --output /tmp/family-filter-sample.json --fs01 FS01001 --limit 3
```

可重複指定 `--fs01` 或使用 `--filter 1` 到 `--filter 5`，分別對應 `FS01001` 到 `FS01005`；各清單合併後依 `CMNO` 去重，每個商品只請求一次詳細資料。指定篩選時不會自動追加預設 `QKQ_ID: 2`，也可明確同時指定兩種清單。篩選回應目前按已觀察到的 `LIST[].ITEM[]` 結構處理，若結構不同會停止。五個篩選不一定構成全部商品的完整分組，需先確認條件是否涵蓋全部商品、有無缺少營養資料的商品，以及是否存在分頁。

先合併五種篩選，只匯出商品 ID 清單，不呼叫詳細資料 API：

```bash
uv run python -m scripts.export_family_foods \
  --output /tmp/family-cmnos.json --list-only \
  --filter 1 --filter 2 --filter 3 --filter 4 --filter 5
```

只查其中一種可單獨使用 `--filter 1`。`--list-only` 輸出的 `status` 是 `ids_collected`，商品 ID 在 `selected_cmnos`，`products` 是空陣列；不表示已取得營養資料。

之後讀取這份清單，每次請求前等待 2 秒，逐筆抓取詳細資料並保存 JSON：

```bash
uv run python -m scripts.export_family_foods \
  --ids-file /tmp/family-cmnos.json \
  --output /tmp/family-foods-details.json --interval 2
```

`--ids-file` 跳過清單 API，也可搭配 `--limit 3` 先試抓三個商品，但不能與清單篩選參數混用。清單檔需保留 `format_version`、`source` 與字串陣列 `selected_cmnos`；若要選取部分商品，可複製清單檔再修改此陣列。詳細匯出保留輸入檔路徑 `ids_file` 供追溯。重跑仍會從選取清單第一筆開始，不會自動續傳。

每次請求前等待 1 秒，可用 `--interval 2` 增加間隔。遇到 HTTP 錯誤、API 非成功回應或格式異常立即停止，不自動重試。輸出檔逐筆原子保存；中斷時已完成商品仍可讀取。既有輸出檔不會被覆寫，重跑請指定新路徑；目前沒有自動續傳功能。

JSON 包含 `format_version`、來源、UTC 擷取時間、指定清單、發現／選取筆數、選取／完成商品 ID 與 `products`。`status: completed` 表示本次選取商品全部取得；`in_progress` 表示尚未完成，匯入時應檢查。單一 `CMNO` 若回傳多筆詳細資料會全部保留，因此 `products` 筆數可能大於商品數。

每筆資料保留 `CMNO`、`PRODNAME`、`CATEGORY_NAME`、`NOTE`、`PROD_PIC`、完整 `NUTRIENTS` 陣列；`CATEGORY_NAME` 保存來源分類名稱，例如「點心零食」，必須是非空字串。保留前導零、未知值 `null` 與原始份量說明，不匯出供應商聯絡資料。此階段不解析份量、不假設營養單位，也不轉成 FoodItem。

`PROD_PIC` 僅保存來源圖片檔名，例如 `003004.1269466.jpg`，不下載圖片。未提供檔名或回傳 `null` 時保存為 `null`，空字串保留原值；顯示端應將這些情況視為沒有圖片。有效檔名的來源網址前綴為 `https://foodsafety.family.com.tw/product_img/`，顯示或匯入時可集中設定此前綴。新增圖片欄位後，舊匯出檔不會自動補值，可保留 CMNO 清單並用 `--ids-file` 重新抓取詳細資料，指定新的輸出檔案。

後續資料庫匯入需另行實作：驗證檔案格式與完成狀態、確認每份／每 100 公克與營養單位、解析 `NOTE`、處理多筆詳細資料、以來源與 `CMNO` 判斷重複，再透過 Service／Use Case 建立 FoodItem。
