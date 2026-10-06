from fastapi import Depends

from app.api.dependencies import require_module
from app.shared.constants import ModuleCode

# 教練端守衛：讀取與刪除只需 FITNESS_COACHING；含動作的寫入另需 EXERCISE_LIB（使用動作庫）
COACH_GUARD = Depends(require_module(ModuleCode.FITNESS_COACHING))
COACH_WRITE_GUARD = Depends(require_module(ModuleCode.FITNESS_COACHING, ModuleCode.EXERCISE_LIB))
