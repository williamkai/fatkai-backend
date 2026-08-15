"""app/core/realtime/ 套件內部共用常數；不對外匯出。"""

FORCE_DISCONNECT_EVENT = "__realtime_force_disconnect__"
"""保留事件名稱：RealtimeSubscriber 收到此事件時呼叫 ConnectionManager.disconnect_user()，
不會被當成一般訊息透過 broadcast_local() 轉發給前端。"""
