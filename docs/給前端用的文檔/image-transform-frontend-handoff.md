# 前端交接：圖片轉換（Image Transform）功能

> 後端已完成並提交於 fatkai-api `dev` 分支（commit `6fe5776`、`228d0f7`、`d2a3cad`），尚未發版。
> 權威來源：後端 OpenAPI（`http://localhost:8000/docs` → **Image Transform** 分組）。本文件與 OpenAPI 衝突時以 OpenAPI 為準。

## 1. 功能概述

使用者上傳一張圖片並選擇風格，後端建立一筆 **Image Transform Job**，交給背景 worker 非同步轉換。轉換完成後，Job 會帶有結果圖的 URL，前端可以並排顯示「原圖 / 結果圖」做比較。

- 主要用途：食物資料庫的代表圖插畫化。
- **非同步**：建立 API 立刻回傳 `pending`，結果要靠**輪詢**取得（第一版沒有推播、沒有 WebSocket）。
- **目前的轉換引擎是佔位版**：worker 只是把原圖複製一份當結果，所以 `result_url` 的圖會和原圖一模一樣。之後換成真正的模型時，**API 契約不會改變**，前端不用跟著改。

## 2. 權限（Module）

- 新增 Module 代碼：**`IMAGE_TOON`**（名稱「圖片卡通化」）。請加入前端的 `SystemModuleCode`（或同等的 module 列舉）。
- 一般使用者需先申請、經 admin 核准後才能使用；**admin 免檢**。
  - 申請：`POST /v1/users/modules/IMAGE_TOON/apply`
  - 查詢自己的模組：`GET /v1/users/modules`
- 沒有權限時，三支 API 都回 **403**，`message` 為 `您沒有 IMAGE_TOON 模組的權限`。
- 核准後使用者需重新整理 token（refresh 或重新登入）才會生效，沿用既有的 module 權限機制即可。
- 導覽列、路由守衛：沒有 `IMAGE_TOON` 的使用者應隱藏入口，或顯示「申請模組」的引導。

## 3. 認證

沿用既有的 **Cookie 認證**（HttpOnly `access_token`），不使用 `Authorization` header。請直接使用前端既有的 HTTP client（含 refresh 機制）。

## 4. API 規格

所有回應都使用既有的統一信封格式：

```json
{ "result": true, "code": "SUCCESS", "message": "Success", "data": { ... } }
```

### 4.1 建立 Job（上傳圖片）

```
POST /v1/image-transforms
Content-Type: multipart/form-data   ← 不是 JSON
```

| 表單欄位 | 型別 | 必填 | 說明 |
|---|---|---|---|
| `file` | File | ✅ | 原圖。JPG / PNG / GIF / WebP，最大 **10 MB** |
| `style` | string | ❌ | 預設 `cartoon`。目前只有 `cartoon` 一個值 |

- 用 `FormData` 送出，**不要手動設定 `Content-Type`**，讓瀏覽器自動帶 boundary。
- 檔案的宣告型別必須和實際內容相符，例如副檔名是 `.png` 但內容是 JPEG 會被拒絕。

成功回應（`data` 為 `ImageTransformRead`，此時 `status` 一定是 `pending`）：

```json
{
  "result": true,
  "code": "SUCCESS",
  "message": "Success",
  "data": {
    "id": 12,
    "style": "cartoon",
    "status": "pending",
    "error_message": null,
    "source_url": "/v1/files/public/3f9c0e6a8b4d4e2f9a1b2c3d4e5f6a7b.jpg",
    "result_url": null,
    "created_at": "2026-09-24T07:50:00Z",
    "completed_at": null
  }
}
```

### 4.2 查詢單筆 Job（輪詢用）

```
GET /v1/image-transforms/{job_id}
```

- 只能查自己的 Job；別人的或不存在的一律回 **404**（`RES_NOT_FOUND`）。
- `succeeded` 時的回應範例：

```json
{
  "data": {
    "id": 12,
    "style": "cartoon",
    "status": "succeeded",
    "error_message": null,
    "source_url": "/v1/files/public/3f9c0e6a8b4d4e2f9a1b2c3d4e5f6a7b.jpg",
    "result_url": "/v1/files/public/9a8b7c6d5e4f40312a1b2c3d4e5f6a7b.jpg",
    "created_at": "2026-09-24T07:50:00Z",
    "completed_at": "2026-09-24T07:50:03Z"
  }
}
```

### 4.3 我的 Job 列表

```
GET /v1/image-transforms?page=1&per_page=20
```

| Query | 預設 | 範圍 |
|---|---|---|
| `page` | 1 | ≥ 1 |
| `per_page` | 20 | 1–100 |

依建立時間**新到舊**排序。`data` 為既有的分頁結構：

```json
{
  "data": {
    "items": [ /* ImageTransformRead[] */ ],
    "total": 3,
    "page": 1,
    "per_page": 20,
    "total_pages": 1
  }
}
```

## 5. TypeScript 型別建議

```ts
export type ImageTransformStyle = 'cartoon'
export type ImageTransformStatus = 'pending' | 'succeeded' | 'failed'

export interface ImageTransformRead {
  id: number
  style: ImageTransformStyle
  status: ImageTransformStatus
  error_message: string | null   // 只有 failed 時有值，可直接顯示給使用者
  source_url: string | null      // 原圖檔案被 admin 刪除時為 null
  result_url: string | null      // 只有 succeeded 時有值；結果檔被刪除時也可能為 null
  created_at: string             // ISO 8601（UTC）
  completed_at: string | null    // succeeded 或 failed 時才有值
}

export interface ImageTransformListParams {
  page?: number
  per_page?: number
}
```

## 6. 狀態機與輪詢

```
pending ──► succeeded   （result_url 有值）
   └──────► failed      （error_message 說明原因）
```

- 狀態只會從 `pending` 變成 `succeeded` 或 `failed` **一次**，之後不會再改變。
- **輪詢建議**：
  - 每 2–3 秒呼叫一次 `GET /v1/image-transforms/{id}`；等待超過 1 分鐘後可退避到 5–10 秒。
  - 狀態變成 `succeeded` 或 `failed` 就**立刻停止**。
  - 頁面隱藏（`document.hidden`）或元件卸載時停止，回到頁面時再繼續。
  - 列表頁中若有 `pending` 的項目，只輪詢那幾筆，或定期重新抓列表。
- 後端會把**建立超過 60 分鐘仍為 `pending`** 的 Job 標記為 `failed`（`error_message`：`處理逾時，請重新上傳`），所以前端不需要自己處理逾時，輪詢不會無限等下去。
- 轉換時間不固定：目前的佔位版幾秒內完成；之後換成生成式模型，可能需要數十秒到數分鐘。UI 請用「處理中」的狀態呈現，**不要寫死預期秒數**。

## 7. 錯誤處理

| HTTP | `code` | 情境 | 建議處理 |
|---|---|---|---|
| 400 | `BIZ_RULE_VIOLATION` | 同時 pending 已達上限：`同時處理中的圖片最多 3 張，請等待完成後再上傳` | 顯示 `message`；上傳前也可以先用列表判斷 pending 數量，停用上傳按鈕 |
| 400 | `BIZ_RULE_VIOLATION` | 檔案不是有效圖片、宣告型別不符、超過 10 MB、檔名問題 | 顯示 `message` |
| 403 | `AUTH_ACCESS_DENIED` | 沒有 `IMAGE_TOON` 模組 | 引導申請模組 |
| 404 | `RES_NOT_FOUND` | Job 不存在或不屬於自己 | 顯示找不到，回到列表 |
| 422 | `VALIDATION_ERROR` | 少了 `file`、`style` 值不合法、分頁參數超出範圍 | 表單驗證訊息 |
| 429 | `RATE_LIMIT_EXCEEDED` | 建立 Job 超過頻率限制（每小時 20 次） | 顯示「請稍後再試」 |
| 503 | `SYS_FILE_STORAGE_UNAVAILABLE` | 伺服器檔案儲存暫時失敗 | 提示稍後重試 |

`failed` **不是 HTTP 錯誤**：API 回 200，但 `data.status === 'failed'`，請顯示 `data.error_message`，並提供「重新上傳」按鈕。

## 8. 圖片顯示

- `source_url`、`result_url` 是**相對於 API 根目錄的路徑**（例如 `/v1/files/public/xxx.jpg`），請用前端既有處理 FileResource 圖片 URL 的方式補上 API base URL，與筆記圖片、食物代表圖的做法相同。
- 這些圖片 URL **不需要登入**就能讀取，可以直接放在 `<img src>`。
- **不要假設副檔名**：目前結果圖的副檔名和原圖相同，之後換成真正的模型可能改成 `.webp`。
- 兩個 URL 都可能是 `null`，要有替代畫面（例如「圖片已移除」）。

## 9. UI 建議

1. **上傳頁**
   - 選擇圖片（可預覽），選擇風格（目前只有 `cartoon`，下拉選單或卡片都可以，保留日後擴充的彈性）。
   - 送出後導向該 Job 的詳情頁，或在同頁顯示進度。
   - 用戶端先檢查檔案大小（≤ 10 MB）和格式，減少無效上傳。
2. **Job 詳情頁**
   - `pending`：顯示原圖 + 處理中動畫。
   - `succeeded`：**原圖 / 結果圖並排比較**，或拖曳分隔線的前後比較滑桿；提供下載或開新分頁檢視結果圖。
   - `failed`：顯示 `error_message` 與「重新上傳」。
3. **我的轉換紀錄列表**
   - 分頁列表，顯示縮圖（有結果就用結果圖，否則用原圖）、狀態標籤、建立時間。
4. 導覽：放在適合的位置（例如工具類選單），只對有 `IMAGE_TOON` 的使用者顯示。

## 10. 範圍外（第一版不做）

- 不需要離線 / PWA Local Mirror 同步：這是線上功能，不要加入 sync 機制。
- 沒有刪除 Job、取消 Job、重新轉換同一張圖的 API；「重新上傳」就是建立新的 Job。
- 沒有推播通知。

## 11. 本機聯調方式

1. 後端：`make run`（API，port 8000）。
2. 另一個終端機：`make worker-image-toon`（啟動轉換 worker；沒啟動的話 Job 會一直停在 `pending`）。
3. 用 admin 帳號登入可以免申請模組；一般帳號需要先申請並由 admin 核准 `IMAGE_TOON`。

## 12. 驗收清單

- [ ] `SystemModuleCode` 加入 `IMAGE_TOON`，沒有模組的使用者看不到入口，或會被引導申請
- [ ] 以 `multipart/form-data` 上傳成功，回傳 `pending`
- [ ] 輪詢在 `succeeded` / `failed` 時停止；頁面隱藏或元件卸載時停止
- [ ] `succeeded` 時可以並排或用滑桿比較原圖和結果圖
- [ ] `failed` 時顯示 `error_message` 並可重新上傳
- [ ] pending 滿 3 筆時的 400、429、403、404 都有對應的提示
- [ ] `source_url` / `result_url` 為 `null` 時畫面不會壞
- [ ] 列表分頁正常，新到舊排序
