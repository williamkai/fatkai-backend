# 全家商品匯入

把全家官網的商品資料整理成可匯入系統的 JSON（Catalog Import，決策見 ADR-0012）。

**要匯入時，只需要 `import/` 裡的 5 個檔案。** 其他都是產生它們的來源與規則，已經是一次性整理好的結果。

## 資料夾

```text
scripts/family_mart/
├── import/      ★ 整理好、要匯入的 JSON（進版控）
│   └── family-import-001.json … 005.json   每檔最多 500 筆，依序匯入
├── source/      爬蟲抓回來的原始資料（進版控）
├── rules/       人工決策（進版控）：fixes.csv 修正欄位、renames.csv 改名、
│                brands.csv 名稱前綴→品牌、links.csv 對應既有食物
├── build.py     轉換程式（source ＋ rules → import）
├── crawl.py     爬蟲程式（很少用）
└── out/         報告等中間檔（不進版控，隨時可刪）
```

## 怎麼匯入

`POST /v1/admin/food-items/import`（Admin 登入）。流程一律是**先試跑、確認、再正式寫入**；API 是全有或全無，失敗那檔不會寫入，重複匯入是安全的。

- **前端匯入頁面**（做好後）：選 `import/` 的檔案，在畫面上勾選選項。
- **Postman（前端還沒做好時臨時測試）**：把檔案內容貼成 body，再加上下列欄位（`dry_run` 先 `true`，確認後改 `false`）：

```json
{ "dry_run": true, "on_existing": "update", "include_edited": true, "update_forks": true, "update_brand": true }
```

依序處理 001 → 005。首次匯入預期：5 檔合計 `failed = 0`，`created` 約 2068、`linked` 21；重複匯入的 `updated`／`skipped` 與 `forks_updated` 以資料庫現況為準。

> `rules/links.csv` 的 21 個食物 id 沿用正式區備份及既有修正（包含 `2820198` → `665` 的瑞穗麥芽牛奶）；本機規則與匯入檔一致不代表正式區仍一致。匯入前須核對這 21 筆仍是相同、未刪除的公開根項目。需要修正時先改 `links.csv`，再 `make family-build`，不要只手改產出的 JSON。

## 什麼時候才需要跑指令

只有改了 `rules/` 或 `source/` 之後：

| 指令 | 做什麼 | 影響 |
|---|---|---|
| `make family-build` | 重新轉換，更新 `import/`，報告在 `out/reports/report.md` | 不連資料庫；只寫 `import/` 與 `out/` |
| `make family-crawl` | 重爬全家網站，結果放 `out/crawl/`，確認後自行複製到 `source/` | 只寫 `out/` |
| `make family-clean` | 清掉 `out/` | 只刪 `out/` |

改完 `make family-build` 後，看 `out/reports/report.md` 的「待決定」是否為 0，再把更新後的 `import/` 一起 commit。

規則檔格式：

- `fixes.csv`：`vendor_product_code,field,value`，`value` 留空代表清空。可改欄位：`serving_unit`、`serving_amount`、`total_servings`、`calories`、`protein`、`fat`、`saturated_fat`、`trans_fat`、`carbohydrates`、`sugar`、`sodium`、`caffeine`、`category_code`、`external_image_url`、`manufacturer`、`brand`（單筆指定品牌，不靠名稱前綴）。
- `renames.csv`：`vendor_product_code,name`。
- `brands.csv`：`prefix,brand`。名稱以 `prefix` 開頭就補上品牌並去掉前綴（`義美厚奶茶` → 品牌「義美」、名稱「厚奶茶」）；長前綴優先；去掉後不足 2 字的不動；去前綴後名稱＋品牌撞名會停止。只收明確的商品品牌，不用製造商當品牌。
- `links.csv`：`vendor_product_code,food_item_id,name`，確認是同一商品的既有食物，匯入時不新建、只新增全家關聯並更新數值。

## 轉換的自動規則

- 身分只看商品代碼（CMNO）。同代碼多筆時取熱量最高者，過敏原取聯集。
- 同名但不同代碼才會自動加註（份量 → 製造商簡稱 → 商品代碼）；`renames.csv` 指定的不會被改。
- 咖啡因統一換算成每份毫克；換算後每 100 毫升超過 100 毫克視為來源誤植，留空並列入報告，用 `fixes.csv` 補。
- 飲料類份量單位寫「毫克」是來源誤植，自動改「毫升」並列入報告。
- 過敏原遇到未知標示會停止，避免資料悄悄遺失。
- 圖片網址 = `https://foodsafety.family.com.tw/product_img/` + 來源檔名。
