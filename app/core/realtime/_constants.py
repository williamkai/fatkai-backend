"""app/core/realtime/ 套件內部共用常數；不對外匯出。"""

FORCE_DISCONNECT_EVENT = "__realtime_force_disconnect__"
"""保留事件名稱：RealtimeSubscriber 收到此事件時呼叫 ConnectionManager.disconnect_user()，
不會被當成一般訊息透過 broadcast_local() 轉發給前端。

用底線包起來、刻意取一個不會跟業務事件（comment_created／chat message_created 等）
撞名的字串，因為 publisher.py 跟 subscriber.py 都只用「事件名稱是不是這個字串」來判斷
是不是這一種特殊訊息，沒有額外的欄位或型別區隔。"""
