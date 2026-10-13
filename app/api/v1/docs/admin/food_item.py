from typing import Any, cast

from app.api.v1.docs.admin._shared import BASE_RESPONSES
from app.api.v1.docs.base_doc import VALIDATION_ERROR_422, doc_from_exc
from app.core.exceptions import BusinessError, ConflictError, NotFoundError

LIST_SUMMARY = "[Admin] 查詢 FoodItem 列表"
LIST_DESC = """
查詢全部 Public 與 Private FoodItem，可依關鍵字、公開狀態及建立者 User ID 篩選。

未提供 `is_public` 時同時回傳 Public 與 Private FoodItem；所有篩選皆於資料庫分頁前套用。
"""
LIST_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)

PATCH_IMAGE_SUMMARY = "[Admin] 設定 Public FoodItem 代表圖片"
PATCH_IMAGE_DESC = """
上傳並設定 Public FoodItem 的Admin-managed shared live image。

- 首次設定只指派Public root；既有空白Fork仍為空白，直到Admin執行`sync-forks`。
- 替換既有圖片時保留FileResource ID；已引用同一FileResource的Fork會立即看到新圖片。
- 本操作不會批次改寫Fork的`image_file_id`。
"""
PATCH_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到食物", examples={"不存在": "找不到該食物項目"})
    | doc_from_exc(
        BusinessError,
        description="目標或圖片不符合規則",
        examples={"非公開根項目": "僅能管理 Public FoodItem 的代表圖片"},
    ),
)

SYNC_IMAGE_SUMMARY = "[Admin] 同步 Public FoodItem 代表圖片至空白 Fork"
SYNC_IMAGE_DESC = """
把 Public FoodItem 的shared live image批次指派給 `image_file_id IS NULL` 的既有 Private Fork，
並把 `external_image_url` 補給該欄位為空的 Private Fork（兩個欄位各自只補空值）。

已有值的欄位不會被覆蓋；重複執行時只會處理仍為空白的 Fork。
完成指派後，未來Admin替換同一FileResource時，該Fork會立即看到最新圖片。
"""
SYNC_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | doc_from_exc(NotFoundError, description="找不到食物", examples={"不存在": "找不到該食物項目"})
    | VALIDATION_ERROR_422
    | doc_from_exc(
        BusinessError,
        description="公開食物尚無代表圖片（自有圖片與外部圖片網址皆為空）",
        examples={"尚未設定": "Public FoodItem 尚未設定代表圖片"},
    ),
)

BULK_SYNC_IMAGE_SUMMARY = "[Admin] 批量同步全部 Public FoodItem 代表圖片至空白 Fork"
BULK_SYNC_IMAGE_DESC = """
掃描全部 Public FoodItem，把代表圖片補給其底下欄位為空的 Private Fork；以單一 SQL 完成並只 commit 一次。

- `image_file_id` 與 `external_image_url` 各自只補空值，已有值的 Fork 欄位不會被覆蓋。
- 沒有任何代表圖片的 Public FoodItem 會被略過，不會報錯。
- `dry_run=true` 只回傳統計（缺檔案圖、缺外部圖、將更新的 Fork 數），不寫入。
- 重複執行是安全的，只會處理仍為空白的 Fork。
"""
BULK_SYNC_IMAGE_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES | VALIDATION_ERROR_422,
)

IMPORT_SUMMARY = "[Admin] 匯入廠商食物資料"
IMPORT_DESC = """
把已正規化的廠商商品批次匯入為 Public FoodItem。僅接受 JSON；
廠商原始格式（如全家 `CMNO`、`NOTE`）須先由 `scripts/` 離線轉換。

## 規則
- 單一請求只針對一個廠商（`vendor_code`），最多 500 筆；廠商與每個 `category_code` 必須已存在且啟用。
- **全有或全無**：預檢全部項目，任何一筆有問題就一筆都不寫入，並在錯誤的 `data` 回報所有問題項目（含 `index` 與原因）。
- `dry_run=true` 回傳同樣的逐筆報告但不寫入；即使有問題也回 200，方便預覽。
- 商品身分為 `(廠商, vendor_product_code)`；名稱與製造商不參與身分，改名後重送仍對應同一商品。

## 兩種寫入模式
- **新建**（預設）：建立 Public FoodItem 並新增此廠商的關聯。
- **連結既有食物**：項目帶 `link_to_food_item_id`（經人工比對確認為同一商品）時，**不建立食物**，
  只新增廠商關聯，或替遷移留下的無商品代碼關聯補上代碼（認領）。目標必須是未刪除的 Public root。
  單純連結保留名稱與營養；搭配 `on_existing=update` 可依下列規則更新來源欄位。
  同廠商同代碼依 `on_existing` 處理；目標已有其他代碼、或代碼屬於另一食物時回報失敗。

## 重新匯入
- 身分已存在時由 `on_existing` 決定：`skip`（預設）略過；`update` 只更新來源擁有的欄位
  （營養素、份量、分類、咖啡因、過敏原、圖片網址、廠商原始分類）。預設保留名稱與品牌。
- `update` 預設略過已被人工編輯（`last_editor_id` 非空）的項目；`include_edited=true` 才一併更新。
- `update_brand=true` 且項目品牌非空時，也更新 `name` 與 `brand`；改名衝突則該筆失敗。
  人工編輯過的項目仍需 `include_edited=true`；新連結可建立，但來源欄位仍受人工編輯保護。
- `description` 不覆蓋；`manufacturer` 只在新建時寫入。
- `include_edited`、`update_brand`、`update_forks` 預設皆為 `false`，啟用時須搭配 `on_existing=update`。
- 匯入不會寫入 `last_editor_id`。
- 預設不會變動任何 Private Fork。`update_forks=true`（需搭配 `update`）才會把同樣的變更套用到 Fork：
  只改「欄位值仍與更新前的公開值相同」的欄位，使用者自己調整過的欄位不動；
  飲食紀錄的快照永遠不動。結果會回報 `forks_updated`。
- 新建項目與既有 Public root 同名同品牌時視為衝突，需改名、排除或改用連結。
"""
IMPORT_RESPONSES: dict[int | str, dict[str, Any]] = cast(
    dict[int | str, dict[str, Any]],
    BASE_RESPONSES
    | VALIDATION_ERROR_422
    | doc_from_exc(NotFoundError, description="找不到廠商", examples={"不存在": "找不到啟用中的廠商：family_mart"})
    | doc_from_exc(
        BusinessError,
        description="預檢有問題，整批未寫入（`data` 為逐筆報告）",
        examples={"預檢失敗": "匯入內容有 2 筆問題，整批未寫入"},
    )
    | doc_from_exc(
        ConflictError,
        description="並行寫入造成唯一性衝突",
        examples={"衝突": "匯入時發生唯一性衝突（可能有並行寫入），請重試"},
    ),
)
