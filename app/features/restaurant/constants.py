"""restaurant feature 內多個模組共用的常數。"""

# 前端直接顯示 message，文字固定（issue #16 第 6 節）；MenuItemService、圖片 use case 與 MealSessionItemService 共用
MENU_ITEM_NOT_FOUND_MESSAGE = "菜色不存在或已刪除"

# 同上（issue #18 第 6 節）；MealSessionService 與 MealSessionItemService 共用
MEAL_SESSION_NOT_FOUND_MESSAGE = "訂購餐次不存在或已刪除"
MEAL_SESSION_CANCELLED_MESSAGE = "已取消的訂購餐次不能修改"

# 顧客菜單與購物車共用相同的隱藏餐次訊息
MEAL_SESSION_UNAVAILABLE_MESSAGE = "訂購餐次不存在或未開放"
MEAL_SESSION_ITEM_NOT_FOUND_MESSAGE = "這道菜色不在此訂購餐次中"

# 序列化同一 User 的購物車寫入，避免並行請求繞過每人上限。
CART_LOCK_NAMESPACE = 0x2E570001
