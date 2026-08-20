# 多 Worker 環境下的 WebSocket 即時推播：用 Redis Pub/Sub 打通 Process 之間的高牆

> 這是一份**學習筆記草稿**，整理我自己在讀 `fatkai-api` 這個專案的 WebSocket 即時推播架構時，搞懂的概念跟程式碼。先寫雛形，之後會邊看邊調整深度、範例跟措辭，最終想整理成一篇公開文章。
>
> 這篇屬於「WebSocket 系列」第二篇，預設讀者已經知道 WebSocket 本身是什麼（handshake、連線生命週期、close code）。還不熟的話先看第一篇：[WebSocket 到底是什麼？從 HTTP 的限制講起](./websocket-basics.md)。

## 0. 為什麼會冒出這篇筆記

我在讀 app 啟動流程的程式碼時，看到這幾行：

```python
note_comments_subscriber = RealtimeSubscriber(
    redis=redis_manager.get_client(),
    connection_manager=connection_manager,
    pattern=NOTE_COMMENTS_CHANNEL_PATTERN,
)
note_comments_subscriber.start()
```

一開始完全看不懂在幹嘛：Redis 不是拿來當快取的嗎？為什麼會跟 WebSocket 扯上關係？「訂閱一個 pattern」又是什麼意思？搞懂之後發現，這其實是**任何用多 process 部署 WebSocket 服務都會遇到的經典問題**，值得整理成一篇通用的筆記，不只是為了看懂這個專案。

## 1. 先弄懂問題本身：WebSocket 連線只活在「一個」process 裡

一般的 REST API 是「無狀態」的：每個請求進來，隨便哪個 process 接到都能處理，處理完就結束，不需要記得誰是誰。

WebSocket 不一樣。使用者一旦連上，這條連線會**長時間保持開啟**，而且這條連線的實體（一個 socket 物件）只會活在「當初接住這個 handshake 請求」的那個 process 的記憶體裡。你沒辦法把一個 Python 物件從 process A 傳到 process B。

問題來了：正式環境通常不會只跑一個 process。像這個專案在正式環境是用 `uvicorn --workers 4` 開四個 process，靠反向代理（load balancer）把流量分散到四個 worker 上。這時候：

- 使用者 A 開一條 WebSocket 連線，連線落在 **worker 2**
- 使用者 B 對同一個資源（例如同一篇筆記）發一個 REST API 請求（例如「新增留言」），這個請求可能落在 **worker 3**

worker 3 寫完資料庫、想要「通知所有正在看這篇筆記的人」的時候，它完全不知道「使用者 A 的連線活在 worker 2」這件事——worker 3 只認得自己記憶體裡的連線清單。如果沒有額外機制，這則留言事件永遠到不了使用者 A。

本機開發用 `make run` 通常只跑一個 process，這個問題完全不會出現，只有在正式環境（多 worker）才會發作，非常容易被忽略，直到上線才發現「怎麼只有 1/4 的使用者收到推播」。

```
      ┌─────────────┐      ┌─────────────┐      ┌─────────────┐      ┌─────────────┐
      │  worker 1   │      │  worker 2   │      │  worker 3   │      │  worker 4   │
      │             │      │  使用者 A    │      │             │      │             │
      │             │      │  的 WS 連線  │      │  收到「新增   │      │             │
      │             │      │  在這裡      │      │  留言」請求   │      │             │
      └─────────────┘      └─────────────┘      └──────┬──────┘      └─────────────┘
                                                          │
                                                  寫完資料庫，然後呢？
                                                  worker 3 不知道 A 在 worker 2 上
```

## 2. 一個常見的誤解：Redis 不是只有「快取」這一種用法

看到這裡我原本以為「加 Redis」只是常見的效能優化（快取），跟這個問題無關。後來才理解：Redis 本質上是一個**多種資料結構的記憶體伺服器**，「當快取用」只是它其中一種能力，跟這裡要解決的問題是完全不同的維度。

可以拆成兩條軸線來看：

**（1）資料結構（拿來存、查資料）**

String、Hash、Sorted Set、List、Set… 這些都是「布告欄」型的用法：寫進去之後，不管誰、什麼時候來查，都查得到，直到過期或被刪除。這個專案裡就有好幾種實際用法：

| 資料結構 | 用途 |
|---|---|
| String（`get`/`set`/`setex`） | token 黑名單、OTP |
| Hash（`hincrby`/`hgetall`） | 聊天室即時在線人數 |
| Sorted Set（`zadd`/`zremrangebyscore`） | rate limit 的滑動時間窗 |
| Pipeline + `WATCH`/`MULTI`/`EXEC` | 需要原子性的多步驟寫入（樂觀鎖交易） |

**（2）訊息機制（拿來轉發，不是拿來查）**

這才是解決「跨 process 通知」問題的關鍵：**Pub/Sub**（Publish/Subscribe）。

可以把兩者的差異想成：

- **資料結構像布告欄**：貼上去之後，隨時經過都看得到。
- **Pub/Sub 像廣播電台**：訊息發出去的那一刻，只有「當下正在收聽」的人聽得到；沒開收音機的人，永遠錯過那段內容，電台也不會幫你重播。

這帶出一個重要性質：**Pub/Sub 訊息完全不會被保存**。即使你把 Redis 的持久化（RDB/AOF）打開，Pub/Sub 訊息本身也不會被寫進去——因為它從來就不是一個 key，持久化機制只管「key 空間」裡的資料。這跟開不開持久化無關，是 Pub/Sub 天生的行為。

> 補充一下：如果需要「訊息可以事後補讀」，Redis 還有另一個叫 **Streams**（`XADD`/`XREAD`，可以搭配 consumer group）的機制，行為更像一個可持久化的訊息佇列。這個專案完全沒用到 Streams——因為 WebSocket 推播只需要服務「當下正連著的使用者」，沒連著的人本來就該重新整理頁面走一般的 REST API 補資料，不需要「離線也能補讀」這種保證。

## 3. 解法：讓 Redis Pub/Sub 當「worker 之間的傳話筒」

理解了 Pub/Sub 的行為後，解法就很直覺了：**每個 worker 各自維護一份純記憶體的連線清單（沒得選，socket 就是只能活在自己的 process），但額外訂閱同一個 Redis 頻道；不管哪個 worker 收到寫入請求，都對這個頻道發布一則事件，其他 worker（包含自己）收到後，各自檢查自己手上有沒有相關的連線，有的話就推播下去。**

這不是這個專案自己發明的做法，是業界處理「多 process WebSocket 廣播」的標準模式（Django Channels 的 Redis channel layer、Socket.IO 的 redis-adapter，都是同一套邏輯）。

畫成完整的鏈路：

```mermaid
sequenceDiagram
    participant User as 留言的使用者
    participant W3 as worker 3（收到 POST /comments）
    participant Redis as Redis（Pub/Sub）
    participant W1 as worker 1（訂閱者）
    participant W2 as worker 2（訂閱者）
    participant A as 使用者 A（WS 連在 worker 2）

    User->>W3: POST /comments（新增留言）
    W3->>W3: 寫入資料庫
    W3->>Redis: PUBLISH note:123:comments {...}
    Note over Redis: 只負責轉發，不儲存
    Redis-->>W1: 收到訊息（W1 手上沒有這個 room 的連線，略過）
    Redis-->>W2: 收到訊息
    W2->>W2: 檢查自己記憶體：有！使用者 A 在看這篇筆記
    W2->>A: send_text()（真正推播到瀏覽器）
```

## 4. 對照實際程式碼

專案裡把這套機制放在 `app/core/realtime/`，拆成幾個角色：

**`ConnectionManager`** — 單一 process 記憶體內的連線清單，`dict[room, set[WebSocket]]`。整個 app 只有一個 instance（singleton），透過依賴注入給每個 WS endpoint 用，大家操作的是同一份記憶體。

```python
# app/core/realtime/connection_manager.py
async def broadcast_local(self, room: str, message: str) -> None:
    """只推播給本 worker 手上、屬於這個 room 的連線；跨 worker 的傳遞由 RealtimeSubscriber 負責。"""
    for websocket in list(self._rooms.get(room, ())):
        await websocket.send_text(message)
```

**`publish_event()`** — 一般 REST endpoint 背後的 Service／Use Case 寫完資料庫後呼叫，負責「發布」。

```python
# app/core/realtime/publisher.py
async def publish_event(redis: Redis, channel: str, event: str, data: AutoSchema) -> None:
    payload = {"event": event, "data": data.model_dump(mode="json")}
    await redis.publish(channel, json.dumps(payload))
```

**`RealtimeSubscriber`** — 每個 worker process 各自持有一份，啟動時對一個 **pattern** 做 `psubscribe`（`p` = pattern，可以用萬用字元），背景跑一條 `asyncio.Task` 持續監聽，收到訊息就轉交給 `ConnectionManager.broadcast_local()`。

```python
# app/core/realtime/subscriber.py（節錄）
async def _dispatch(self, channel: str, raw: str) -> None:
    await self._connection_manager.broadcast_local(channel, raw)
```

**channel 跟 room 是同一個字串**：`note_comments_channel(note_id)` 這個函式算出 `note:123:comments` 這種格式，WS endpoint 登記連線時用同一個函式算出同一個 room key，兩邊才能對得上。而 `psubscribe` 訂閱的是萬用字元 pattern `note:*:comments`，一次涵蓋「所有筆記」，不用每篇筆記動態訂閱/取消訂閱。

**訂閱清單集中管理**：app 啟動時要建立哪些 `RealtimeSubscriber`（目前是「筆記留言」跟「聊天室訊息」兩組，各自獨立的 pattern，彼此收不到對方的訊息），集中放在 `app/core/realtime/registry.py`，之後要加新的訂閱者只需要在清單裡加一行，不用去動 app 啟動流程的程式碼。

## 5. 一個特例：強制斷線（踢人／刪房）也走同一條路

聊天室有「房主把某人踢出去」「房間被刪除」這種需求，需要**主動把某個使用者（或整個 room）的 WebSocket 連線關掉**，而不是推播一則訊息給前端。這個指令一樣要跨 worker 傳遞（被踢的人可能連在任何一個 worker 上），所以走的是同一個 Redis 頻道，只是用一個保留的事件名稱（`FORCE_DISCONNECT_EVENT`）跟一般訊息區分：

- `_dispatch()` 收到訊息後，先檢查事件名稱是不是這個保留字
- 是的話呼叫 `ConnectionManager.disconnect_user()` / `disconnect_room()` 直接關連線，**不會**被誤送到前端
- 不是的話才照一般流程 `broadcast_local()`

## 6. 名詞小抄

| 名詞 | 白話解釋 |
|---|---|
| worker / process | 一個獨立跑起來的 app 副本，有自己的記憶體，彼此不共用變數 |
| `ConnectionManager` | 單一 worker 記憶體裡的 WebSocket 連線清單 |
| Redis Pub/Sub | 訊息轉發機制，不儲存，只有「當下在聽」的人收得到 |
| `publish` | 發布一則訊息到某個頻道，發完就結束，不等、不知道有沒有人收到 |
| `subscribe` / `psubscribe` | 訂閱一個頻道／一個萬用字元 pattern，開始監聽 |
| channel | Pub/Sub 的頻道名稱，這裡拿來當「room」的識別字串 |
| Redis Streams | Pub/Sub 的近親，差別是**會保存**訊息、可以事後補讀，這專案沒用到 |

## 7. 前端怎麼串接這個 WS（概念層，不是這個 repo 的程式碼）

`fatkai-api` 是純後端 repo，前端另外放在別的 repo，這裡先整理**通用的 WebSocket client 概念**，之後對照到實際前端程式碼再回來補充細節。

**連線狀態機**：前端維護的連線大致會經過這幾個狀態：

```
connecting → open → (等收到後端的 JOINED 事件才算「真正可用」) → closed / reconnecting
```

第一篇筆記提過，`accept()` 完成只代表 handshake 完成，不代表業務驗證（登入、密碼、封鎖檢查）已經跑完。所以前端不能只看瀏覽器的 `onopen`，還要等收到這個專案自訂的 `joined` 事件（`_send_joined()`，`app/api/v1/endpoints/chat/chat_room_ws.py:260-264`）才可以開始打「需要成員資格已存在」的 REST API（例如拉歷史訊息、拉成員清單）。

**該不該重連，要看 close code**：瀏覽器的 `onclose` 事件會帶一個 `event.code`，前端要依這個值決定行為，不是一律重連：

- `1000`（正常關閉）：使用者自己離開房間，不用重連
- 這個專案自訂的 `4001`／`4002`（`CHAT_WS_CLOSE_BANNED`／`CHAT_WS_CLOSE_PASSWORD_INCORRECT`，`app/features/chat/constants.py:48-52`）：業務邏輯明確拒絕，重連也沒用，應該顯示對應錯誤訊息，不要自動重試
- 其他非預期斷線（例如網路中斷、伺服器重啟）：才需要重連

**重連策略**：常見做法是「指數退避（exponential backoff）+ 隨機抖動（jitter）」——第一次斷線後等 1 秒重試，失敗再等 2 秒、4 秒、8 秒⋯⋯上限通常設幾十秒封頂，並在每次等待時間上加一點隨機值，避免大量客戶端在伺服器重啟後同一時間點集體重連造成瞬間流量尖峰（這在多使用者同時斷線重連時特別重要，例如部署換版讓所有連線同時斷掉）。

**重連之後，錯過的訊息怎麼辦？** 這是呼應第 2 節的重點：Pub/Sub 不保存訊息，斷線期間發生的事件是真的收不到的，重連只是重新建立一條新連線，**不會自動補發過去錯過的內容**。這個專案的因應方式是：重連成功、收到 `joined` 事件後，前端應該重新打一次 REST API 把當前狀態整個拉一次（例如聊天室的最新訊息列表、在線人數），用「重新拉全量」取代「補讀差量」，簡單但足夠——這也是為什麼這個架構選 Pub/Sub 而不是 Streams（見第 10 節）。

## 8. Chat 在線人數是怎麼算的

這是推播機制的一個具體應用案例：聊天室的「目前在線 N 人」不是額外系統，是**把在線狀態存進 Redis Hash，再借用同一條 Pub/Sub 路徑推播出去**。

**資料結構**：`chat_room_online:{room_id}` 這個 Hash，`field = user_id`，`value = 該使用者目前開著的連線數`（`chat_room_online_members_key()`，`app/features/chat/constants.py:60-65`）。注意 value 存的是**連線數**，不是「是否在線」的布林值——這是為了處理「同一人開多個分頁/裝置」的情境：使用者同時開兩個分頁，關掉其中一個，不該被判定為離線，所以用計數而不是存在與否。

**寫入端**（`app/api/v1/endpoints/chat/chat_room_ws.py:156-175`）：

```python
async def _mark_online(redis, channel, room_id, user_id) -> None:
    key = chat_room_online_members_key(room_id)
    await redis.hincrby(key, str(user_id), 1)     # 連線數 +1
    await redis.expire(key, CHAT_ROOM_ONLINE_MEMBERS_TTL_SECONDS)  # 滑動 TTL 續命
    await _publish_online_members(redis, channel, room_id)         # 推播最新在線名單
```

`_mark_offline()` 結構完全對稱，差別只是 `hincrby(..., -1)`。這裡有個容易忽略但很重要的設計：**遞減到 0 甚至負數時，刻意不刪除這個 field**。原因是如果用「遞減後歸零就刪除 field」，會跟「同一使用者剛好在另一個請求重新連線（+1）」形成競態——遞減判斷用的是讀到的舊值，跟另一個並行請求的寫入交錯時，可能把剛寫回的在線狀態整個誤刪。所以讀取端（`_online_user_ids()`）一律用**「目前值 > 0」**判斷是否在線，不看 field 存不存在；field 數量上限就是房間成員數，不會無界增長，也不需要額外清理。

**滑動 TTL**：每次 `_mark_online`／`_mark_offline` 都會重新 `expire()`，只要房間還有連線異動就會續命；完全沒人連線異動的房間，Hash 最終自然過期，避免 worker 異常中止（沒有機會執行 `_mark_offline` 收尾）時的殘留計數永久留在 Redis 裡。

**推播這一步，走的是同一條路**：`_publish_online_members()`（`chat_room_ws.py:185-195`）讀出目前在線的 user_id 清單，呼叫的還是第 4 節介紹過的同一個 `publish_event()`，只是事件類型換成 `ChatEventType.ONLINE_COUNT_CHANGED`。這說明一件事：**這整套 Pub/Sub 機制不是只為了「留言/訊息」設計的，而是一個通用的「把任何事件廣播給房間內所有 worker」的管道**，在線人數變化只是眾多事件類型的其中一種。

## 9. Rate limit／連線數上限：兩層各自負責什麼

WS endpoint 有兩種截然不同的保護機制，容易搞混，但解決的是不同問題。

**第一層：Rate limit（限制「頻率」）**

用 `check_rate_limit()`（`app/core/rate_limit.py`）擋「同一個來源在短時間內做太多次某件事」，例如：

- 連線本身：`chat_ws_connect_times=10`／`chat_ws_connect_seconds=60`（`app/core/config.py:133-134`）——60 秒內同一 IP 最多嘗試建立 10 次連線
- 每則聊天訊息：`chat_message_send_times=20`／`chat_message_send_seconds=60`（`config.py:135-136`）——60 秒內最多發 20 則訊息，擋洗版

演算法是 **Sliding Window**，用 Redis Sorted Set 實作：把每次請求的時間戳當 score 存進去（`ZADD`），先清掉窗口外的舊記錄（`ZREMRANGEBYSCORE`），再用 `ZCARD` 數窗口內還剩幾筆，超過門檻就拒絕。整段包在一個 pipeline 裡一次送出，確保「清舊記錄→加新記錄→計數」是原子操作。這裡有個值得注意的設計：**fail-closed**——如果 Redis 當下出錯，直接拒絕請求，不是放行（`rate_limit.py:65-71`），安全優先於可用性。

**第二層：連線數上限（限制「同時存在多少條長連線」）**

`ConnectionManager.can_connect()`（`connection_manager.py:43-48`）在真正登記連線前先檢查兩個門檻（`app/core/config.py:144-145`）：

- `max_per_room=200`：單一 room（一篇筆記／一個聊天室）最多同時 200 條連線
- `max_per_ip=20`：單一 IP 最多同時 20 條連線

這跟 rate limit 是不同維度的問題：rate limit 管「嘗試的頻率」（單位時間內連幾次、發幾則訊息），連線數上限管的是「**同時活著的長連線數量**」——WebSocket 是長連線，就算你只連了 1 次（沒有觸犯 rate limit），這條連線可能一直開著佔用伺服器資源（記憶體、檔案描述符）到使用者關掉分頁為止。如果沒有這層限制，一個異常熱門的房間，或是單一惡意來源開一堆分頁，都可能把伺服器連線資源耗盡，影響到其他使用者——這是 rate limit 管不到的問題，需要獨立的容量檢查。

## 10. 如果要「離線也能補讀」：從 Pub/Sub 換成 Streams 的成本

第 2 節提過 Redis Streams（`XADD`/`XREAD`/consumer group）是 Pub/Sub 的近親，差別是會保存訊息。這裡整理一下：如果之後真的有「使用者離線期間錯過的事件，上線後要能補讀」這種需求，換成 Streams 大概要付出什麼代價，值不值得。

**要換掉的東西不只是 `publish()` → `XADD`：**

- **廣播語意要重新設計。** Pub/Sub 的 `psubscribe` 天生是「訂閱的每個人都收到全部訊息」，這正好符合現在「每個 worker 都要收到，才能各自 fan-out 給自己手上的連線」的需求。Streams 的 consumer group 預設語意剛好相反：**一組 consumer group 裡，一則訊息只會發給其中一個 consumer**，不是每個都收到。要在 Streams 上做出「每個 worker 都收到」的效果，得讓**每個 worker 各自用自己專屬的 consumer group**（例如 group name 帶 worker id），這樣才能維持現在的 fan-out 行為——多一層要管理的狀態。
- **要處理 ack／未確認訊息的重新認領。** Streams 要求 consumer 讀完訊息後明確 `XACK`，沒 ack 的訊息會留在 pending 清單裡；worker 中途掛掉，要有邏輯（`XCLAIM`/`XAUTOCLAIM`）把這些「卡住沒人認領」的訊息交給還活著的 worker，不然就永遠卡在那裡。現在的 Pub/Sub 完全不用管這件事，因為它本來就不保證送達。
- **要決定保留策略。** Streams 會一直累積訊息，不會像 Pub/Sub 一樣發完即忘，得設定 `MAXLEN` 之類的修剪策略，決定「保留最近多少筆／多久」，不然記憶體會無限成長——這是全新的容量規劃問題，現在完全不存在。
- **而且它解決的其實是另一個問題。** 「補讀」的價值在於使用者離線期間的內容不會憑空消失；但這個專案目前的因應方式是「重連後前端重新打 REST API 拉最新狀態」（見第 7 節），效果上使用者一樣看得到最新資料，只是不是用「事件重播」的方式呈現，而是「直接看最終結果」。兩者對「一般網頁重新整理」這種情境幾乎等價。

**結論（目前立場）**：這個專案目前不需要 Streams。真正會需要「即使離線也要收到通知」的場景（例如「有人在你不在線時 @ 你」），這個 repo 其實已經有另一條路在處理了——`NotifyOfflineMembersUseCase`（Web Push，見 `docs/planning/chat-push-background-queue.md`），走的是「推播到裝置系統通知」而不是「WS 重播」，更貼近使用者真正的需求（人根本沒開網頁，WS 補讀了也看不到）。如果之後真的出現「使用者在線、但這個分頁曾經短暫斷線，想要無縫補上斷線期間的差量」這種更細緻的需求，才值得重新評估 Streams；在那之前，維護 Pub/Sub 的簡單性划算得多。

## 11. 待補充（TODO）

- [ ] 對照實際前端 repo 的 WS client 程式碼，把第 7 節從「概念」補成「這個專案實際怎麼做」
- [ ] Web Push（`NotifyOfflineMembersUseCase`）跟這篇的 WS Pub/Sub 是兩條平行的推播路徑，值得另外寫一篇整理兩者怎麼分工
- [ ] `docs/planning/chat-push-background-queue.md` 提到的 arq 背景佇列改造完成後，回來補一段「WS 訊息迴圈為什麼不能被推播卡住」
