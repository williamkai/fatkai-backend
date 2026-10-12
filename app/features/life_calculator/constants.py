LIFE_CALCULATOR_PEOPLE_MAX_PER_USER = 20
"""每位使用者可建立的追蹤對象上限。

`GET /life-calculator/people/` 刻意不分頁（自己＋家人的名單很短），因此上限放在建立端而不是讀取端，
讓「不分頁」有明確的有界前提。兩個併發建立請求理論上可超出 1 筆，屬可接受的個人專案邊界
（known-design §32）。"""

LIFE_CALCULATOR_INTEGER_MAX = 2_147_483_647
LIFE_GOAL_NOTE_MAX_LENGTH = 1000
