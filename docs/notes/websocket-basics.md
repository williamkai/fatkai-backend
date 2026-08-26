# WebSocket 到底是什麼？從 HTTP 的限制講起

> 這是一份**學習筆記草稿**，屬於「WebSocket 系列」的第一篇：先把 WebSocket 本身是什麼、為什麼需要它講清楚。
>
> 讀完這篇再接 <a href="https://fatkai.idv.tw/articles/70" target="_blank" rel="noopener noreferrer" style="color: #42b983; text-decoration: underline; cursor: pointer;">多 Worker 環境下的 WebSocket 即時推播：用 Redis Pub/Sub 打通 Process 之間的高牆</a>  ，那篇會直接跳進「Redis Pub/Sub」的細節，是建立在這篇的基礎上。

## 0. 為什麼要先寫這篇

在整理 Redis Pub/Sub 那篇筆記時發現，如果讀者連 WebSocket 本身是什麼、跟一般 API 差在哪裡都不清楚，直接跳進「多 worker 廣播」這種進階問題會很難跟上。所以拆成兩篇：這篇專講 WebSocket 本身，下一篇才講「架在多 process 環境下要多解決什麼問題」。

## 1. 先從 HTTP 的限制講起

我們平常寫的 REST API，用的是 HTTP，它的溝通模式是**一問一答**：

1. 前端發一個 request（例如 `GET /notes/123`）
2. 後端處理完，回一個 response
3. 這條連線的「這一回合」就結束了

這個模式有兩個限制，在做「即時」功能時會卡住：

- **只能前端主動問，後端沒辦法主動講話。** 如果我要做「有新留言就馬上通知使用者」，用 HTTP 的話，後端沒有辦法憑空「推」一個訊息給前端——前端不問，後端就沒有管道講話。
- **每個 request 都要重新建立連線**（或至少重新走一次 request/response 週期），有連線建立的開銷，不適合「高頻率、雙向」的溝通。

### 土法煉鋼的解法：Polling

在 WebSocket 普及之前，常見的做法是 **Polling（輪詢）**：前端每隔幾秒鐘就發一次 `GET /notes/123/comments`，自己主動問「有沒有新的？」。這樣「感覺上」是即時的，但代價很大：

- 大部分的請求都是白問的（沒有新資料還是要問），浪費頻寬跟伺服器資源
- 想要「更即時」就只能把輪詢間隔縮短，資源浪費更嚴重
- 永遠有「輪詢間隔」這段延遲，不是真正的即時

進階一點的版本是 **Long Polling（長輪詢）**：前端發出請求後，後端**故意不馬上回應**，而是把這個連線「掛著」，等到真的有新資料才回應；前端收到回應後馬上再發一次。比 Polling 省資源，但本質上還是「一問一答」，只是把「答」的時間點延後而已。

## 2. WebSocket：讓連線「留著」，雙方都能隨時講話

WebSocket 解決的就是這個根本問題：建立一條**持久、雙向**的連線，建立好之後，前端後端**誰都可以隨時主動傳訊息給對方**，不用每次都重新問一次。這種「兩邊都能主動講話」的特性叫 **全雙工（full-duplex）**，跟 HTTP 的「一問一答」是完全不同的溝通模型。

用生活化的類比：

- **HTTP 像寄信**：你寄一封信問對方問題，對方收到才回信給你；每次要講新的事，都要重新寄一封信。
- **WebSocket 像講電話**：撥通之後，兩邊都可以隨時開口說話，話筒不用掛掉重播。

|              | Polling            | Long Polling                     | WebSocket                          |
| ------------ | ------------------ | -------------------------------- | ---------------------------------- |
| 連線型態     | 短連線，重複建立   | 短連線，但故意拖長回應時間       | 一條長連線，建立後持續使用         |
| 誰能主動講話 | 只有前端（發問）   | 只有前端（發問，只是後端拖著答） | 前端、後端都可以                   |
| 即時性       | 差，取決於輪詢間隔 | 較好，但仍是一問一答             | 好，事件發生就能立刻推             |
| 資源開銷     | 高（大量無效請求） | 中                               | 低（連線建立一次，之後都是小封包） |

> 補充：還有一種叫 **SSE（Server-Sent Events）** 的技術，也是「後端可以主動推」，但只能單向（後端→前端），前端不能透過同一條連線回傳資料，協定也比 WebSocket 簡單。如果需求是「只需要後端單向推播、不需要前端即時回傳」，SSE 有時候是更輕量的選擇；這個專案選 WebSocket 是因為聊天室需要前端也能透過同一條連線送訊息（雙向），留言推播雖然單向就夠，但為了跟聊天室共用同一套連線管理機制，也用 WebSocket 實作。

## 3. WebSocket 連線是怎麼「長」出來的：從一個 HTTP request 升級

這是最容易誤解的地方：**WebSocket 連線一開始其實是一個 HTTP request**，不是憑空生出一條新的連線。整個過程叫 **握手（handshake）**：

1. 前端發一個很普通的 HTTP request，但帶了兩個特殊 header：

Connection: Upgrade
Upgrade: websocket

意思是「我想跟你要一般 HTTP 溝通，但如果你支援的話，我想把這條連線『升級』成 WebSocket」。

後端如果支援，就回一個特殊的狀態碼 `101 Switching Protocols`，表示「好，我答應了，接下來這條連線的溝通方式改變了」。

從這一刻起，同一條底層的 TCP 連線就不再照 HTTP 的規則走，改成 WebSocket 的訊框（frame）格式，雙方開始可以隨時互相傳訊息，直到有一方主動關閉。

為什麼要設計成「先過 HTTP 再升級」，而不是一開始就用一個全新的協定？主要是因為這樣可以**直接複用瀏覽器/伺服器/防火牆/反向代理既有的 HTTP 基礎設施**（同一個 port 80/443、可以帶 Cookie、可以做同源檢查），不用另外開一個獨立的協定跟連接埠。這也是為什麼在這個專案裡，WS 的認證還是能透過 HTTP Cookie（`access_token`）來做——因為 handshake 那一刻本質上還是一個 HTTP request，Cookie 會照樣被帶上。

## 4. 連線的生命週期：connect → 收送訊息 → close

一條 WebSocket 連線大致會經過三個階段：

**(1) 建立連線（accept）**

伺服器端要先呼叫類似 `websocket.accept()` 的動作，完成 handshake、把狀態碼 `101` 回給瀏覽器。這一步做完之後，瀏覽器端的 `onopen` 事件就會觸發，前端會認為「連線已經建立好了」。

這裡有個容易踩到的坑：**`accept()` 只代表 handshake 完成，不代表後端的業務驗證（例如檢查密碼、檢查是否被封鎖）已經做完**。如果 `accept()` 之後還要做這些檢查，前端理論上會有一個短暫的時間差，收到 `onopen` 但後端其實還在驗證。實務上常見的處理方式是：驗證完成後，後端主動送一個「JOINED／ready」事件，前端要等到收到這個事件才真正把連線當作「可以用」。

**(2) 持續收送訊息**

連線建立後，雙方可以用類似 `send_text()` / `receive_text()` 的方式互丟訊息，格式通常是文字（JSON 字串）或二進位。這個階段可能持續幾秒到幾小時不等，取決於使用者停留多久。

**(3) 關閉連線（close）**

任何一方都可以主動關閉連線，關閉時會帶一個 **close code**（一個數字）：

- `1000`：正常關閉
- `1001`~`1015`：協定層定義的各種標準狀況（例如 `1008` 是「違反政策」、`1013` 是「稍後再試」）
- `4000`~`4999`：**保留給應用程式自訂**，協定本身不賦予任何意義，完全由後端自己定義、前端自己解讀（例如「密碼錯誤」用哪個數字、「被踢出去」用哪個數字，都是雙方自己約定的）

close code 本質上只是一個數字，沒有內建的文字說明；如果想讓前端知道「為什麼被關閉」，通常要嘛讓前端自己維護一份「數字 → 文字」的對照表，要嘛在關閉時額外帶一段簡短的 reason 文字（協定有支援，但長度有限）。

## 5. 對照這個專案的寫法

用這個專案的 `note_comment_ws` / `chat_room_ws` endpoint 對照一下上面講的生命週期：

```python
@router.websocket("/{room_id}/ws")
async def chat_room_ws(websocket: WebSocket, ...) -> None:
 await websocket.accept()          # (1) 完成 handshake

 # 業務驗證：登入狀態、房間密碼、是否被封鎖……
 # 驗證失敗就 websocket.close(code=...) 直接關閉，不會進到下一步

 await _send_joined(websocket)     # 驗證都通過，主動告訴前端「真的可以用了」

 while True:
     raw = await websocket.receive_text()   # (2) 持續收訊息
     ...                                     # 處理、寫資料庫、推播給其他人
 # 連線中斷（前端關閉或例外）時跳出迴圈，做 (3) 的清理
```

這裡還沒有牽涉到「多個 worker process」的問題——這支 endpoint 自己怎麼收發訊息、怎麼驗證、怎麼關閉，都只跟**這一條連線**有關。「一則事件要怎麼廣播給所有正在看同一個房間的其他連線（可能落在別的 worker 上）」，才是下一篇筆記在討論的主題。

## 6. 名詞小抄

| 名詞                         | 白話解釋                                                             |
| ---------------------------- | -------------------------------------------------------------------- |
| Handshake                    | WebSocket 連線建立前的「升級」過程，本質上是一個特殊的 HTTP request  |
| `101 Switching Protocols`    | Handshake 成功時的 HTTP 狀態碼，代表「協定已切換」                   |
| Full-duplex（全雙工）        | 雙方都能隨時主動傳訊息，不用一問一答                                 |
| Frame（訊框）                | WebSocket 底層傳輸的訊息單位                                         |
| Close code                   | 關閉連線時附帶的數字，1000-1015 是協定保留、4000-4999 給應用程式自訂 |
| Polling / Long Polling / SSE | 在 WebSocket 之外，其他做「即時」功能的替代方案，各有取捨            |

## 7. 訊框（Frame）格式（背景知識，選讀）

> **這節在講什麼、為什麼只需要「知道」就好**：這節講的是 WebSocket 協定底層怎麼包資料，跟你實際開發時會摸到的東西是不同層次。**這些細節從頭到尾都由瀏覽器跟後端 library（uvicorn / `websockets`）自動處理，你的程式碼不會讀到、也不會設定 opcode**，不需要背 bit 位置，更不用期待能在 DevTools 裡直接看到「0x1」這種數字寫在畫面上。實務開發只要知道「有這一層、大致在幹嘛」就夠了，真正要花心力的是第 8、9 節「怎麼用」跟「斷線怎麼辦」。類比開車：這節等於是「引擎大概怎麼運作」，知道一點有助於理解車子的行為，但開車不需要先懂引擎——第 8、9 節才是方向盤、油門、煞車。

先釐清一個最容易搞混的地方：**你在 DevTools 或程式碼裡實際看到的 JSON（例如 `{"event": "message_created", "data": {...}}`）跟這節講的 frame，是完全不同的兩層**：

```text
┌──────────────────────────────────────────┐
│ WebSocket Frame（協定層，opcode 在這裡）    │ ← 瀏覽器／後端 library 自動處理，你的程式碼碰不到
│  ┌──────────────────────────────────┐    │
│  │ {"event": ..., "data": {...}}     │    │ ← 應用層信封，這個專案自己設計的格式
│  └──────────────────────────────────┘    │
└──────────────────────────────────────────┘
```

- **外層（frame / opcode）**：協定怎麼包這包資料——文字、二進位、還是心跳。你呼叫 `send_text()` / `ws.send(JSON.stringify(...))` 的當下，library 就自動包成 Text frame，全程你不會經手，也不需要經手。
- **內層（`{event, data}`）**：這是這個專案自己發明的應用層格式，跟 WebSocket 協定本身沒有關係——這才是你平常寫程式真正會處理、會關心的東西。

下面這張表只是讓你知道「外層信封上會分哪幾種類別」，知道有這回事即可，實務上幾乎不會主動去查它：

| opcode | 名稱 | 用途 |
| --- | --- | --- |
| `0x0` | Continuation | 接續前一個尚未傳完的訊息（見下方「分片」） |
| `0x1` | Text frame | payload 是合法 UTF-8 文字 |
| `0x2` | Binary frame | payload 是原始 bytes |
| `0x8` | Close | 關閉連線，帶 close code（見第 4 節） |
| `0x9` | Ping | 心跳探測 |
| `0xA` | Pong | 回應 Ping |

> 對照 DevTools：Network → WS → 點進連線 → **Messages**（有些版本叫 Frames）分頁，才會看到一行一個 frame 的清單；只看 Headers 分頁是看不到任何 frame 的，那邊顯示的是 handshake 那個 HTTP request/response，跟這節講的 frame 是第 3 節提過的「升級之前」那個階段。而且 Messages 分頁也不會寫「opcode: 0x1」這種字樣——它已經幫你翻譯成 Text/Binary，或直接顯示 Ping/Pong，你看到的內容就是解開 frame 之後的 payload（也就是上面說的內層 JSON）。真的想肉眼看到 raw 的 0x1 bit，要用 Wireshark 之類的工具抓 TCP 封包，這對日常開發沒有實際幫助，純粹是背景原理。

**Text frame vs Binary frame**

- Text frame：瀏覽器端 `event.data` 收到的是 string。這個專案幾乎全走這條路——`send_text()` / `receive_text()`，payload 是 JSON 字串（對照 `chat_room_ws.py` 的 `_send_error()`／`_send_joined()`，兩者都是 `json.dumps({"event": ..., "data": ...})` 後用 `send_text()` 送出）。選文字格式的好處是可以直接在瀏覽器 DevTools 看到明文，除錯方便；這個專案的即時事件量不大，效能不是要考慮二進位格式的理由。
- Binary frame：瀏覽器端 `event.data` 會是 `Blob` 或 `ArrayBuffer`（依 `binaryType` 設定）。適合傳圖片、音訊、或自訂二進位協定（例如 protobuf）。這個專案目前沒有用到。

**分片（Fragmentation）**

一則訊息可以拆成多個 frame 傳送：第一個 frame 的 opcode 是 `0x1`/`0x2` 且 `FIN=0`，中間用 `0x0`（continuation）接續、`FIN=0`，最後一個 continuation frame 的 `FIN=1` 表示整則訊息結束。這通常是底層 library 在傳輸大 payload 時自動切割，應用層幾乎不用手動處理——`send_text()` 這類高階 API 會自動幫你組裝/拆解，你收到的永遠是完整的一則訊息。

**Masking（遮罩）**

規格要求：**從瀏覽器送到伺服器**的 frame 一定要用一組隨機的 masking key 做 XOR 遮罩；**伺服器送到瀏覽器**的 frame則不遮罩。這是安全機制，目的是防止有心人精心構造 WebSocket payload，去污染企業/ISP 共享代理伺服器的 HTTP 快取（讓中介者難以把 payload 誤判成合法的 HTTP 內容）。這件事完全由瀏覽器和 server 端 library 自動處理，應用層程式碼不會、也不需要碰到。

**Ping / Pong（心跳）**

`0x9`（ping）／`0xA`（pong）是協定內建的心跳機制，用途有兩個：確認連線還活著、避免中間的 NAT／負載平衡器因太久沒有封包往來而把連線當成 idle 砍掉。任何一方都可以送出帶著任意 payload 的 ping frame，收到的一方**必須**盡快回一個帶相同 payload 的 pong frame。這條心跳頻道跟你的業務訊息（text/binary frame）是分開的，不會混進你收到的訊息裡。

> 對照這個專案：`chat_room_ws.py`、`note_comment_ws.py` 裡完全看不到任何 ping/pong 程式碼——這是刻意的。FastAPI 底層走 uvicorn + `websockets` library，預設就會自動送 ping（`ping_interval` 預設 20 秒）並等 pong（`ping_timeout` 預設 20 秒沒回應就判定死連線、主動關閉）。心跳交給協定層處理，應用層只專心處理業務邏輯。

瀏覽器端有個限制要記住：JavaScript 的 `WebSocket` API **沒有**開放手動送 ping frame 的方法（沒有 `ws.ping()`）；瀏覽器收到伺服器的 ping 會自動回 pong，但應用層無法主動發起協定層的 ping。如果想在前端做「應用層心跳」（跟協定層 ping/pong 是兩回事），通常是自訂一個 JSON 訊息，例如 `{"event": "ping"}`，用一般的 `send()` 送出，後端收到再回 `{"event": "pong"}"`——本質上只是借用「心跳」這個詞，走的是 text frame，不是協定層 opcode。

## 8. 瀏覽器端 `WebSocket` API 的實際用法

前端要用 WebSocket，核心就是 `new WebSocket(url)` 產生的物件，配上四個事件跟兩個方法：

```js
const ws = new WebSocket("wss://api.example.com/v1/chat/rooms/123/ws?password=xxx");

ws.onopen = () => {
  // handshake 完成、瀏覽器收到 101 才會觸發；不代表後端業務驗證（登入、房間密碼……）已經跑完
  console.log("連線已建立");
};

ws.onmessage = (event) => {
  const payload = JSON.parse(event.data); // 這個專案的訊息信封固定是 {event, data}
  switch (payload.event) {
    case "joined":
      // 對照 ChatEventType.JOINED：收到這個才代表成員資格真的 commit 了，
      // 這之前不該打歷史訊息／成員清單這類要求「成員資格已存在」的 REST API
      break;
    case "message_created":
      // 一般訊息事件
      break;
    case "error":
      // 對照 _send_error()：只影響這一條連線（例如發言太快、格式錯誤），不用整個重連
      break;
  }
};

ws.onclose = (event) => {
  console.log(`連線關閉：code=${event.code}, reason=${event.reason}`);
  // 該不該重連，就是看這個 code——見第 9 節
};

ws.onerror = () => {
  // 注意：event 幾乎不帶任何有用資訊，規格刻意不洩漏細節（避免資訊外洩）
  // onerror 之後幾乎一定緊接著觸發 onclose，真正該處理判斷邏輯的地方是 onclose，不是 onerror
};

ws.send(JSON.stringify({ content: "哈囉" }));
ws.close(1000, "使用者主動離開");
```

**`readyState`**：物件隨時可以查的目前狀態，四個值：

| 值 | 常數 | 意義 |
| --- | --- | --- |
| `0` | `CONNECTING` | handshake 進行中 |
| `1` | `OPEN` | 可以收送訊息 |
| `2` | `CLOSING` | 正在關閉 |
| `3` | `CLOSED` | 已關閉（或從未連上） |

幾個容易忽略的細節：

- **Cookie 會自動帶上**：對照第 3 節提過的，handshake 本質上是一個 HTTP request，所以瀏覽器發起 `new WebSocket(...)` 時，同源（或符合 CORS/Cookie 規則）的 `access_token` Cookie 會自動夾帶，不需要在 JS 裡手動加 header——這也是這個專案的 WS 認證能沿用 `AccessTokenCookie` 機制的原因。
- **`close()` 的 code 有限制**：瀏覽器端呼叫 `ws.close(code, reason)` 時，`code` 只能是 `1000` 或 `3000`–`4999`，其他協定保留碼（如 `1002`、`1008`）瀏覽器會直接丟出例外拒絕——這些碼的語意是「協定/伺服器層級才能宣告的關閉原因」，前端沒有資格自稱。
- **`onerror` 幾乎沒資訊**：規格刻意不透過 `onerror` 洩漏連線失敗的細節（例如區分「DNS 解析失敗」跟「伺服器拒絕」），避免被拿來做網路探測。想知道「為什麼斷線」，看 `onclose` 的 `event.code`／`event.reason`，不要指望 `onerror`。

## 9. 斷線重連策略

`onclose` 幾乎一定會被觸發——不管是使用者自己關掉分頁、網路中斷、伺服器重啟、還是 ping/pong timeout。前端要做的不是「一律重連」，而是先看 `event.code` 判斷這次斷線**該不該**重連。

對照這個專案目前會用到的 close code：

| code | 誰送出 | 該不該自動重連 |
| --- | --- | --- |
| `1000` 正常關閉 | 使用者主動 `close()`／伺服器優雅關閉 | 不要 |
| `1006`（瀏覽器產生，協定上不會真的出現在線上） | 網路直接斷、ping/pong timeout、或 `accept()` 之前就被拒絕（見第 4 節的坑） | 可以，但要退避 |
| `1008` Policy Violation | `note_comments_ws`：筆記不存在／不可留言；`chat_room_ws`：登入失效、房間不存在 | 通常不要無腦重連——條件不會馬上改變；如果是「token 過期」這種可恢復的情況，應該是「先刷新 token，成功才重連一次」，而不是無條件狂重試 |
| `1013` Try Again Later | 兩支 WS 的 rate limit／房間容量已滿 | 要，且要退避 |
| `4001` `CHAT_WS_CLOSE_BANNED` | 已被移出聊天室 | 不要，直接跳提示給使用者，重連也沒用 |
| `4002` `CHAT_WS_CLOSE_PASSWORD_INCORRECT` | 密碼未帶或錯誤 | 不要自動重連，應該讓使用者重新輸入密碼再手動連線 |

**指數退避（Exponential Backoff）+ 抖動（Jitter）**

重連間隔如果固定（例如每次都等 1 秒），一旦是伺服器重啟造成大量客戶端同時斷線，所有客戶端會在同一秒一起重連，瞬間打爆剛重啟的伺服器（俗稱 thundering herd）。標準做法：

1. 每次重試失敗，等待時間翻倍（`1s → 2s → 4s → 8s ...`），並設一個上限（例如 30 秒）避免無限拉長。
2. 在等待時間上疊加一段隨機的「抖動」，讓每個客戶端的重試時間點錯開。
3. 設一個最大重試次數，超過就停止並提示使用者「請重新整理頁面」，不要無限重試下去。

一個簡化版的重連管理器：

```js
class ReconnectingSocket {
  constructor(url) {
    this.url = url;
    this.attempt = 0;
    this.maxAttempt = 8;
    this.shouldReconnect = true;
    this.connect();
  }

  connect() {
    this.ws = new WebSocket(this.url);
    this.ws.onopen = () => { this.attempt = 0; };
    this.ws.onclose = (event) => this._handleClose(event);
  }

  _handleClose(event) {
    const noRetryCodes = new Set([1000, 4001, 4002]); // 正常關閉／被封鎖／密碼錯誤
    if (!this.shouldReconnect || noRetryCodes.has(event.code)) {
      return; // 交給 UI 顯示對應提示，不重連
    }
    if (this.attempt >= this.maxAttempt) {
      // 通知使用者：連線失敗，請重新整理
      return;
    }
    const base = Math.min(1000 * 2 ** this.attempt, 30000);
    const jitter = Math.random() * base * 0.3;
    this.attempt += 1;
    setTimeout(() => this.connect(), base + jitter);
  }

  close() {
    this.shouldReconnect = false;
    this.ws.close(1000, "使用者主動離開");
  }
}
```

**重連之後，別忘了「補漏」**

WebSocket 協定本身沒有「重連後自動補發斷線期間錯過的訊息」這回事——這條新連線就是一條全新的連線，會重新走一次第 4/5 節講過的完整生命週期（handshake → 業務驗證 → 加入房間）。對照這個專案的 `JOINED` 事件語意：前端拿到新連線的 `joined` 事件後，通常還要主動打一次「歷史訊息」之類的 REST API，把斷線期間可能錯過的內容補回來，而不是假設 WebSocket 會自動幫你補齊。

## 10. 延伸閱讀

- 下一篇：<a href="https://fatkai.idv.tw/articles/70" target="_blank" rel="noopener noreferrer" style="color: #42b983; text-decoration: underline; cursor: pointer;">多 Worker 環境下的 WebSocket 即時推播：用 Redis Pub/Sub 打通 Process 之間的高牆</a> —— 這篇講完「一條連線」，下一篇講「很多條連線、很多個 process 時要怎麼互相通知」。

## 11. 待補充（TODO）

- [x] WebSocket 的訊框格式再深入一點（text frame / binary frame / ping-pong 心跳）——見第 7 節
- [x] 瀏覽器端 `WebSocket` API 的實際用法（`onopen`/`onmessage`/`onclose`/`onerror`）——見第 8 節
- [x] 斷線重連策略（前端要怎麼判斷該不該重連、要不要做退避重試）——見第 9 節
- [ ] 多分頁/多裝置情境下，同一使用者的重連跟「在線人數」計算會不會互相干擾（對照 `chat_room_ws.py` 的 `_mark_online`／`_mark_offline` 用連線數而非布林值的設計）
- [ ] 行動裝置瀏覽器切到背景時，WebSocket 連線的存活情況跟回到前景後的重連時機


---


