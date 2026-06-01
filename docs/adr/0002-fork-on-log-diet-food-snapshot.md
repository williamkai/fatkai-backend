# DietLog 永遠關聯 Private FoodItem（Fork-on-Log 模式）

DietLog 建立時，若使用者指定的是 Public FoodItem，系統自動為該使用者建立一份 Private FoodItem（Fork），`parent_id` 指向來源公開食物，`is_public = false`。DietLog 最終關聯的永遠是這份 Fork，而非公開食物本身。Fork 對同一使用者是冪等的——若已存在則直接重用。

這樣設計是因為 Public FoodItem 由社群共同維護，資料會隨時間修改（品牌成份調整、輸入錯誤修正）。若 DietLog 直接關聯公開食物，歷史紀錄的熱量計算會隨社群編輯而悄悄改變，破壞歷史紀錄的不變性。Private Fork 讓每位使用者擁有一份獨立副本，不受公開食物後續修改影響。

DietLog 另外儲存 Snapshot 欄位（食物名稱、品牌、單位），確保即使 Fork 被使用者刪除，歷史計算資料仍完整，並讓批次熱量統計可免除 JOIN。

## Considered Options

- **DietLog 直接關聯 Public FoodItem**：實作最簡單，但歷史記錄會因社群編輯而改變，破壞不變性。
- **Fork-on-Log（採用）**：DietLog 永遠指向 Private Fork，公開食物修改不影響個人歷史，代價是每位用戶對每筆公開食物產生一份副本。
- **DietLog 完全複製食物資料（無 FK）**：最強的不變性，但喪失「使用者可調整自己的 Fork」的彈性。
