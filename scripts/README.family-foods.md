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
  --output data/family_mart/cmnos.json --list-only \
  --filter 1 --filter 2 --filter 3 --filter 4 --filter 5
```

只查其中一種可單獨使用 `--filter 1`。`--list-only` 輸出的 `status` 是 `ids_collected`，商品 ID 在 `selected_cmnos`，`products` 是空陣列；不表示已取得營養資料。

之後讀取這份清單，每次請求前等待 2 秒，逐筆抓取詳細資料並保存 JSON：

```bash
uv run python -m scripts.export_family_foods \
  --ids-file data/family_mart/cmnos.json \
  --output data/family_mart/foods-details.json --interval 1
```

`--ids-file` 跳過清單 API，也可搭配 `--limit 3` 先試抓三個商品，但不能與清單篩選參數混用。清單檔需保留 `format_version`、`source` 與字串陣列 `selected_cmnos`；若要選取部分商品，可複製清單檔再修改此陣列。詳細匯出保留輸入檔路徑 `ids_file` 供追溯。重跑仍會從選取清單第一筆開始，不會自動續傳。

每次請求前等待 1 秒，可用 `--interval 2` 增加間隔。詳細資料階段，單筆商品失敗不會中斷整批：詳細資料 API 回 `RESULT_CODE: 99`／`查無資料`（清單抓取後被下架）記入 `skipped_cmnos`；其他失敗（HTTP 錯誤、非成功代碼、格式異常）記入 `failed_cmnos`（含 `cmno` 與 `reason`）。連續 5 筆失敗視為被限流或來源異常，保存進度後中止。清單階段的錯誤仍立即停止，且不自動重試。結束後請檢查這兩個陣列。輸出檔逐筆原子保存；中斷時已完成商品仍可讀取。既有輸出檔不會被覆寫，重跑請指定新路徑；目前沒有自動續傳功能。

JSON 包含 `format_version`、來源、UTC 擷取時間、指定清單、發現／選取筆數、選取／完成商品 ID 與 `products`。`status: completed` 表示本次選取商品全部取得；`in_progress` 表示尚未完成，匯入時應檢查。單一 `CMNO` 若回傳多筆詳細資料會全部保留，因此 `products` 筆數可能大於商品數。

每筆資料保留 `CMNO`、`PRODNAME`、`VEND_DESC`（製造商名稱，缺值為 `null`）、`CATEGORY_ID`、`CATEGORY_NAME`、`NOTE`、`PROD_PIC`、完整 `NUTRIENTS` 陣列、`ANAPHY`（過敏原字串陣列，缺值為空陣列）；`CATEGORY_NAME` 保存來源分類名稱，例如「點心零食」，必須是非空字串。保留前導零、未知值 `null` 與原始份量說明，不匯出製造商地址與電話（`ADDR`、`TEL`）、原料來源 `RASRC`、認證 `AUTH_TYPE` 與其他顯示用欄位。此階段不解析份量、不假設營養單位，也不轉成 FoodItem。

`PROD_PIC` 僅保存來源圖片檔名，例如 `003004.1269466.jpg`，不下載圖片。未提供檔名或回傳 `null` 時保存為 `null`，空字串保留原值；顯示端應將這些情況視為沒有圖片。有效檔名的來源網址前綴為 `https://foodsafety.family.com.tw/product_img/`，顯示或匯入時可集中設定此前綴。新增圖片欄位後，舊匯出檔不會自動補值，可保留 CMNO 清單並用 `--ids-file` 重新抓取詳細資料，指定新的輸出檔案。

後續資料庫匯入需另行實作：驗證檔案格式與完成狀態、確認每份／每 100 公克與營養單位、解析 `NOTE`、處理多筆詳細資料、以來源與 `CMNO` 判斷重複，再透過 Service／Use Case 建立 FoodItem。

## 資料檔位置

| 位置 | 內容 | 是否納入版本控制 |
|---|---|---|
| `data/family_mart/foods-details.json` | 爬蟲原始資料（含製造商、過敏原、分類 ID）；一切轉換的來源 | 是 |
| `data/family_mart/cmnos.json` | 商品代碼清單；重爬時給 `--ids-file` | 是 |
| `data/family_mart/fixes.csv`、`renames.csv` | 人工確認過的欄位修正與名稱，重新轉換時帶入 | 是 |
| `tmp/family-import/` | 轉換產出（批次檔、報告、Postman 請求檔）與 DB 匯出的 `db_public_roots.tsv`、`links.csv` | 否（`tmp/` 已忽略，可隨時刪除重產生） |

`links.csv` 內的 `food_item_id` 綁定當時資料庫的食物，**換資料庫（例如正式區）時必須重新匯出 `db_public_roots.tsv` 並重跑轉換，不可沿用**。

## 轉成 Catalog Import 匯入檔

`scripts/build_family_import.py` 把爬蟲 JSON 轉成 `POST /v1/admin/food-items/import` 接受的正規化 JSON，**不連資料庫**。

```bash
# 1. 從 DB 匯出現有 Public 食物（每筆廠商關聯一列；沒有關聯的食物廠商欄位為空）
docker exec <db 容器> psql -U <user> -d <db> -At -F $'\t' -c "
  select f.id, f.name, coalesce(f.brand,''), f.calories, f.serving_amount, f.serving_unit,
         coalesce(f.manufacturer,''), coalesce(v.code,''), coalesce(i.vendor_product_code,'')
  from food_items f
  left join food_vendor_items i on i.food_item_id = f.id
  left join food_vendors v on v.id = i.vendor_id
  where f.parent_id is null and f.is_public and f.deleted_at is null
  order by f.id" > tmp/family-import/db_public_roots.tsv

# 2. 轉換並比對
uv run python -m scripts.build_family_import \
  --input data/family_mart/foods-details.json \
  --output-dir tmp/family-import \
  --existing tmp/family-import/db_public_roots.tsv \
  --fixes-file data/family_mart/fixes.csv \
  --rename-file data/family_mart/renames.csv
```

輸出（`tmp/family-import/`）：

| 檔案 | 內容 |
|---|---|
| `family-import-001.json` … | 可直接匯入的批次，每批最多 500 筆（API 上限）；**有待決定項目時，那些項目不會出現在這裡** |
| `report.md` | 去重差異、自動加註的名稱、欄位無法確定（如咖啡因）、與 DB 衝突、疑似同商品 |
| `link-candidates.csv` | 疑似與 DB 既有食物是同一商品的候選（`high`＝同名且熱量／份量相同；`name`＝同名但營養不同；`possible`＝名稱相近且熱量相同） |
| `names-changed.csv` | 被自動加註的名稱（只有「同名但不同 CMNO」才會加註），可改完後當作 `--rename-file` 傳回 |
| `caffeine-check.csv` | 每個有咖啡因資料的商品：來源原文、每份毫克的換算結果與換算時的假設，供逐筆核對 |
| `packages.csv` | 「本包裝含多份」的商品：每份、份數、整包總量與整包熱量；營養素一律是每份，整包要乘份數，可據此決定名稱要不要註明整包規格 |
| `pending.csv` | 尚未決定、因而未寫入匯入檔的項目與原因 |
| `category-seed.json` | `CATEGORY_MAP` 對應的分類種子（遷移檔已內建同一組） |

### 人工決策（用檔案回饋，不必手改 JSON）

重新執行同一個指令並加上下列參數，直到 `report.md` 的「待決定」為 0：

- `--link-file`：確認是同一商品的列。直接把 `link-candidates.csv` 刪到只剩要連結的列再傳回即可，欄位只需 `vendor_product_code,food_item_id`。匯入時不建立新食物，只為該食物新增這家廠商的關聯；若該食物已有這家廠商但沒有商品代碼的關聯（遷移時留下的），會補上代碼。
  匯入時再加 `"on_existing": "update"` 與 `"include_edited": true`，連結的同時會把該食物的營養素、份量、分類、過敏原、圖片改成全家的數值（名稱不改，要改名用編輯食物 API）。
  再加 `"update_forks": true`，會把同樣的變更套用到這些食物的**私人 Fork**（你實際記飲食時選的是 Fork）：只改「仍與更新前公開值相同」的欄位，你自己調整過的欄位不動；已記下的飲食紀錄不變。先用 `dry_run` 看 `forks_updated` 數量。
- `--fixes-file`：`vendor_product_code,field,value`，逐筆修正欄位（`value` 留空代表清空，必填欄位不可清空）。可修正 `serving_unit`、`serving_amount`、`total_servings`、`calories`、`protein`、`fat`、`saturated_fat`、`trans_fat`、`carbohydrates`、`sugar`、`sodium`、`caffeine`、`category_code`、`external_image_url`、`manufacturer`。例如：

  ```csv
  vendor_product_code,field,value
  1547573,caffeine,80
  1432869,serving_unit,毫升
  ```

  修正檔套用在合併之後、改名與加註之前，重新爬取也不會遺失；也可以直接改爬蟲 JSON，但重爬會被覆蓋。
- `--rename-file`：`vendor_product_code,name`，指定最終名稱。
- `--exclude-file`：每行一個不匯入的 CMNO，`#` 開頭為註解。

### 自動規則

- 身分只看 CMNO。同一個 CMNO 有多筆（常是同集團不同登記公司）時合併成一筆：整筆取**熱量最高**者，**過敏原取聯集**；有差異的都列在報告「合併時有差異」。
- 只有「同名但不同 CMNO」才會自動加註：先用份量，不夠再用製造商簡稱，最後用商品代碼；已用 `--rename-file` 指定的不會被改。
- DB 已有該全家商品代碼時不需連結也不算衝突，匯入會依代碼自動辨識為既有食物。
- 過敏原中文標示對照 `ALLERGEN_MAP`，遇到未知標示會停止，避免資料悄悄遺失。
- `CAFFEINE` 是自由文字，統一換算成**每份毫克**：`20mg/100mL以下` 且每份 375 毫升 → 20 × 3.75 = 75 毫克。只有「每 N 毫升」且份量單位是毫升才換算；「以下」是標示門檻，照數字當作上限填入（對限制咖啡因偏保守，實際可能更低）。現做飲料（咖啡、手搖飲）來源給的本來就是整杯毫克，直接採用。
- 飲料類（一般飲料、現做飲料）的份量單位寫成「毫克」是來源誤植，自動更正為「毫升」並列入報告；飲料類以「公克」計量的凍飲（如茶凍）換算咖啡因時視為 1 公克 ≈ 1 毫升（單位本身不改）。
- 換算出來每 100 毫升超過 100 毫克視為來源誤植，**留空並列入報告**，不猜測，請用 `--fixes-file` 補。
- 圖片網址 = `https://foodsafety.family.com.tw/product_img/` + `PROD_PIC`。

### 匯入

先用 `dry_run` 看報告（任何問題也回 200），確認後再正式寫入；每批一次請求：

```bash
# body = 批次檔內容加上 "dry_run": true，在 Swagger（/docs）或 curl 帶 Admin Cookie 送出
```

重新匯入時加 `"on_existing": "update"`：只更新營養素、份量、分類、咖啡因、過敏原與圖片，不改名稱；被人工編輯過的食物預設不覆蓋。

### 送出（`scripts/post_catalog_import.py`）

認證用 HttpOnly Cookie：先在瀏覽器以 Admin 登入，從開發者工具（Application → Cookies）複製 `access_token` 的值。依序送出所有批次，任何一批失敗就停止（API 全有或全無，失敗那批不會寫入）：

```bash
# 1. 先試跑，不寫入：看 created／linked／forks_updated 是否符合預期
uv run python -m scripts.post_catalog_import --cookie "<access_token 的值>" \
  --files tmp/family-import/family-import-00*.json \
  --update --include-edited --update-forks --dry-run

# 2. 確認後去掉 --dry-run 正式寫入
uv run python -m scripts.post_catalog_import --cookie "<access_token 的值>" \
  --files tmp/family-import/family-import-00*.json \
  --update --include-edited --update-forks
```

`--base-url` 預設 `http://localhost:8000`；對正式區執行前，先確認該環境已套用遷移、已有廠商與分類。重複執行是安全的（已存在的會被辨識並略過或更新）。
