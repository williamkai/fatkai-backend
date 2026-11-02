"""restaurant feature 內多個模組共用的常數。"""

# 前端直接顯示 message，文字固定（issue #16 第 6 節）；MenuItemService、圖片 use case 與 MealSessionItemService 共用
MENU_ITEM_NOT_FOUND_MESSAGE = "菜色不存在或已刪除"

# 同上（issue #18 第 6 節）；MealSessionService 與 MealSessionItemService 共用
MEAL_SESSION_NOT_FOUND_MESSAGE = "訂購餐次不存在或已刪除"
MEAL_SESSION_CANCELLED_MESSAGE = "已取消的訂購餐次不能修改"
