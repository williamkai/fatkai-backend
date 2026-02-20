# app/api/dependencies/__init__.py

# 1. 導出最常用的 User 物件
from .auth import CurrentSuperUser, CurrentUser, TokenDep

# 3. 導出 DB Session (偶爾需要直接操作 Transaction 時用)
from .core import DBSessionDep

# 2. 導出所有的 Service 依賴 (API 主要用的東西)
from .services import AdminServiceDep, AuthServiceDep, FoodItemServiceDep, TokenServiceDep, UserServiceDep

# 注意：我們通常 *不導出* repos，因為 Router 不應該直接呼叫 Repo
