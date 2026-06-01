# Public FoodItem 採用 Wiki 模式編輯，不保留版本歷史

任何持有 nutrition Module 的使用者皆可直接修改 Public FoodItem，系統僅記錄 `last_editor_id` 作為最低限度的稽核軌跡，不維護完整的編輯版本歷史。

目前使用者規模極小，完整版本歷史屬過度設計。若公開食物資料遭到錯誤修改，可透過現有使用者的 Private Fork（`parent_id` 指向公開食物）查詢 Fork 中保存的歷史數值，再手動更正公開食物。`last_editor_id` 提供最基本的問責依據。

若未來使用者規模顯著成長，需重新評估是否引入版本歷史或提案審核機制。
