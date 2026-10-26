"""PublicNoteUseCase 私有常數。"""

from enum import StrEnum

# 導覽文章的 tag 命名規則：`guide:<ModuleCode 值 | GuideTopic 值>`（例如 guide:DIET_LOG、guide:WEIGHT_ENERGY_ANALYSIS）
# 前端與 URL 不出現此前綴，由後端組出
GUIDE_TAG_PREFIX = "guide:"
# 單一類型最多回傳篇數（有界集合，不分頁）
GUIDE_NOTES_MAX = 20


class GuideTopic(StrEnum):
    """情境導覽主題（跨模組的使用情境，非單一模組說明）；值不得與 ModuleCode 撞名，由單元測試把關。

    前端首頁「能幫你做什麼」卡片以此為 key：新增卡片時於此加一個值，並同步前端 NoteGuideTopic。"""

    OVERVIEW = "OVERVIEW"  # 總覽
    WEIGHT_ENERGY_ANALYSIS = "WEIGHT_ENERGY_ANALYSIS"  # 體重熱量分析：攝取對照 TDEE 與體重趨勢
    WORKOUT_PROGRESS = "WORKOUT_PROGRESS"  # 訓練成長：重量與頻率的進步
    SPENDING_ANALYSIS = "SPENDING_ANALYSIS"  # 花費分析：財務收支的分類統計
    APP_INSTALL = "APP_INSTALL"  # 安裝成 App：PWA 安裝與離線使用
