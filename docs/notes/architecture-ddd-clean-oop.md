# 架構觀念筆記：DDD、Clean Architecture、物件導向與本專案的取捨

> 性質：個人學習筆記，不是規範。專案規則以 `AGENTS.md`、`CONTEXT.md`、`docs/adr/` 為準。
> 起因：常聽到 DDD、Clean Architecture、「把邏輯封裝進物件」，但自己的架構是慢慢改出來的，不確定差異在哪、是否該換。
> 圖表使用 Mermaid（GitHub、VS Code 預覽、多數筆記網站支援）。

---

## 0. 先講結論

1. **架構跟語言關係不大，跟「問題的規模與類型」關係很大。** Python 可以做 DDD / Clean Architecture，只是社群主流風格是「資料結構 + 函式」，不是 Java 式的「一切皆物件」。
2. **這些架構不是越進階越好**，每一種都是為了解決特定痛點而生。沒有那個痛點，硬套只會增加成本。
3. **本專案的複雜度類型是「功能多、併發安全、離線同步、權限」**，不是「單一概念的業務規則極度糾纏」。前者靠分層、Use Case、鎖、冪等鍵、ADR 處理；後者才是 DDD 的主場。
4. **本專案其實已經在做 DDD 與 Clean Architecture 裡最有價值的部分**（統一語言、功能邊界、交易邊界、純函式抽規則），只是沒用那些名詞。
5. **判斷準則：先有具體的痛，再選手段。** 不是「書上說應該」，也不是「別人都這樣」。

---

## 1. 名詞地圖：這些東西在不同層級

很多混淆來自把不同層級的東西放在一起比較。

```mermaid
flowchart TB
    subgraph L1[層級一：思維與溝通方法]
        DDD[DDD 領域驅動設計<br/>如何和業務對話並建模]
    end
    subgraph L2[層級二：程式碼組織方式]
        CA[Clean Architecture / Hexagonal<br/>依賴方向規則]
        VS[Feature-oriented / Vertical Slice<br/>按功能切目錄]
        LA[Layered 分層<br/>Controller-Service-Repository]
    end
    subgraph L3[層級三：程式設計風格]
        OOP[物件導向 封裝行為進物件]
        FP[函式風格 資料 + 純函式]
    end
    DDD -.可搭配.-> CA
    DDD -.常搭配.-> OOP
    CA --> LA
    VS -.可與.-> LA
    LA --> OOP
    LA --> FP
```

| 名稱 | 本質 | 回答的問題 |
|---|---|---|
| DDD | 建模與溝通方法論 | 業務複雜時，怎麼讓工程師和業務講同一種話、把系統切對邊界？ |
| Clean Architecture | 依賴方向規則 | 怎麼讓業務邏輯不被框架、資料庫綁死？ |
| Layered 分層 | 技術職責切分 | 怎麼讓收請求、做業務、存資料各管各的？ |
| Feature-oriented | 目錄切分策略 | 改一個功能時，怎麼不用在一堆資料夾間跳？ |
| 物件導向封裝 | 程式風格 | 怎麼保證某份狀態不會被亂改？ |

這五個**不互斥**，可以任意組合。

---

## 2. 分層架構（Layered）：最基礎的一種

```mermaid
flowchart TB
    A[Endpoint / Controller<br/>收請求、回應] --> B[Service<br/>業務邏輯]
    B --> C[Repository<br/>資料庫存取]
    C --> D[(Database)]
```

- 依賴方向：**上層依賴下層**。Service 直接知道 Repository、也直接知道 ORM Model。
- 優點：簡單、直觀、大部分 Web 專案夠用。
- 缺點：業務邏輯會和資料庫模型綁在一起；Service 容易越長越肥。

本專案的基底就是這個，再加上 Use Case 與 Feature 切分（第 6 節）。

---

## 3. Clean Architecture（Hexagonal / Ports and Adapters）

### 3.1 核心想法只有一個

> **依賴方向要反過來：業務邏輯在最內層，不依賴任何外部技術；外部技術依賴業務邏輯。**

```mermaid
flowchart LR
    subgraph 外層[外層：技術細節]
        WEB[FastAPI]
        ORM[SQLAlchemy / PostgreSQL]
        REDIS[Redis]
        MAIL[Email 服務]
    end
    subgraph 中層[中層：應用流程]
        UC[Use Case]
    end
    subgraph 內層[內層：業務核心]
        DOM[Entity / 業務規則]
    end
    WEB --> UC
    UC --> DOM
    ORM -.實作介面.-> UC
    REDIS -.實作介面.-> UC
    MAIL -.實作介面.-> UC
```

### 3.2 對比：傳統分層 vs Clean Architecture

```mermaid
flowchart LR
    subgraph 傳統分層
        direction TB
        S1[Service] --> R1[Repository 實作] --> M1[ORM Model] --> DB1[(DB)]
    end
    subgraph Clean
        direction TB
        S2[Use Case] --> P2[Repository 介面 Protocol]
        R2[Repository 實作] -.實作.-> P2
        R2 --> M2[ORM Model]
        S2 --> E2[純業務 Entity]
        R2 -.轉換.-> E2
    end
```

差別在三點：

1. Use Case 依賴的是**介面**（Python 用 `Protocol`），不是具體的 Repository。
2. 有一層**純業務 Entity**，不繼承 ORM、不 import SQLAlchemy。
3. Repository 負責在「ORM Model」和「純 Entity」之間**轉換**。

### 3.3 它買到什麼

| 好處 | 前提 |
|---|---|
| 業務邏輯單元測試不需要資料庫 | 規則複雜到值得測 |
| 能換資料庫、換外部服務 | 真的有換的需求 |
| 同一套業務可以掛多種入口（HTTP、CLI、排程、MQ） | 真的有多入口 |

### 3.4 它的代價

- 每個概念多出 Entity、ORM Model、Mapper、Interface 四五個東西。
- 欄位改一次要改多處。
- 新進者要先理解整套規則才能寫第一行。

---

## 4. DDD（領域驅動設計）

### 4.1 先釐清「Domain」是什麼

**Domain（領域）= 你的軟體要解決的現實世界問題範圍。**

- 本專案：個人生活管理（記帳、健康、營養、運動、筆記…）。
- 記帳這個子領域的 domain 規則，例如：
  - 轉帳要兩個帳戶同時變動
  - 負債帳戶欠款不可低於零
  - 收入與支出必須有分類，且類型要對得上

**Domain 邏輯 = 與技術無關的業務規則。** 換框架、換資料庫，規則不變。

**非 Domain 的 = 技術細節。** HTTP 怎麼收、SQL 怎麼寫、Redis 快取、JWT 驗證。

### 4.2 DDD 分戰略（Strategic）與戰術（Tactical）兩半

```mermaid
flowchart TB
    DDD[DDD]
    DDD --> S[戰略設計 Strategic<br/>溝通與邊界]
    DDD --> T[戰術設計 Tactical<br/>程式碼建模]
    S --> S1[Ubiquitous Language 統一語言]
    S --> S2[Bounded Context 邊界上下文]
    S --> S3[Context Map 上下文關係]
    T --> T1[Entity]
    T --> T2[Value Object]
    T --> T3[Aggregate]
    T --> T4[Domain Service]
    T --> T5[Repository 介面]
    T --> T6[Domain Event]
```

**重點：戰略設計對任何規模都有用；戰術設計只有複雜業務才值得。**

### 4.3 戰略設計（對你最有用的一半）

| 概念 | 白話 | 本專案對應 |
|---|---|---|
| Ubiquitous Language | 工程師、文件、程式碼、資料庫都用同一套詞 | `CONTEXT.md` |
| Bounded Context | 不同概念範圍各有自己的規則和定義，彼此少牽扯 | `app/features/<name>/` |
| Shared Kernel | 多個範圍共用的小核心 | `user` 功能（被外鍵引用） |
| 決策紀錄 | 為什麼這樣設計 | `docs/adr/` |

```mermaid
flowchart LR
    subgraph finance[finance 範圍]
        FA[Account]
        FT[Transaction]
        FG[Goal]
    end
    subgraph health[health 範圍]
        HB[BodyMetric]
    end
    subgraph nutrition[nutrition 範圍]
        ND[DietLog]
    end
    subgraph user[user 範圍 Shared Kernel]
        U[User]
    end
    FA --> U
    HB --> U
    ND --> U
    UC[Use Case 跨範圍協調] --> finance
    UC --> health
    UC --> nutrition
```

注意：各範圍**不互相 import**，需要協調時走 `use_cases/`。這就是 Bounded Context 的實踐。

### 4.4 戰術設計：名詞逐個解釋

| 名詞 | 白話 | 例子 |
|---|---|---|
| Entity | 有「身分」的物件，屬性變了仍是同一個 | 帳戶（改名字還是那個帳戶） |
| Value Object | 沒有身分，只看值，通常不可變 | 金額 100 元、日期範圍 |
| Aggregate | 一組必須一起保持一致的物件，只能從根進入修改 | 訂單 + 訂單明細，只能透過訂單改明細 |
| Aggregate Root | Aggregate 的唯一入口 | 訂單 |
| Domain Service | 規則涉及多個 Entity、放不進任何一個時 | 轉帳計算 |
| Repository（DDD 版） | 讓 Domain 以「集合」方式取得 Aggregate 的介面 | `accounts.get(id)` |
| Domain Event | 「某事發生了」的訊息 | `TransactionCreated` |

### 4.5 Aggregate 示意（UML 類別圖）

以「訂單」為例，說明為什麼要有 Aggregate：

```mermaid
classDiagram
    class Order {
        +id
        +status
        +add_item(product, qty)
        +remove_item(item_id)
        +pay()
        +cancel()
    }
    class OrderItem {
        +product_id
        +quantity
        +unit_price
    }
    class Money {
        +amount
        +currency
    }
    Order "1" *-- "many" OrderItem : 擁有
    OrderItem --> Money : 單價
```

規則：外部**不能**直接改 `OrderItem`，只能呼叫 `Order.add_item()` / `remove_item()`。這樣「訂單總額必須等於明細加總」「已付款不可改明細」這類規則只需要寫在 `Order` 一處，不可能被繞過。

### 4.6 DDD 要解決的核心問題（一個故事）

> 圖書館系統。業務說：「逾期超過 30 天的會員不能借書。」
> 這條規則散在：借書 API、續借 API、後台批次借書，三處寫法略有不同。
> 某天業務改成 45 天，你改了兩處，漏了一處，出 bug。

DDD 戰術設計的解法：規則放在「它所屬的物件」上，所有入口都必須經過它。

```python
class Member:
    def borrow(self, book):
        if self.overdue_days() > 30:
            raise 逾期過久不可借書
        if len(self.borrowed) >= 5:
            raise 超過借閱上限
        self.borrowed.append(book)
```

**一句話總結：DDD 戰術設計 = 規則集中放在所屬物件上，不要散在各個 Service。**

沒有「規則散落、改一處漏一處」的問題，就不需要它。

---

## 5. 「Domain Model」到底是什麼？為什麼要抽這層？

這是最容易困惑的地方，單獨講清楚。

### 5.1 兩種 Model

| | ORM Model（資料庫模型） | Domain Model（領域模型） |
|---|---|---|
| 目的 | 對應資料表 | 表達業務概念與規則 |
| 長相 | 欄位 + 關聯 | 欄位 + **行為（規則）** |
| 知道資料庫嗎 | 知道（繼承 Base、有 Column） | 不知道（純 Python） |

### 5.2 為什麼教科書要把它們分開

```mermaid
flowchart LR
    A[Domain Model<br/>純 Python<br/>只有業務概念] <-->|Mapper 轉換| B[ORM Model<br/>對應資料表]
    B <--> C[(Database)]
```

理由：**讓「業務怎麼想」和「資料怎麼存」可以各自演化。** 例如資料庫為了效能做了反正規化、拆表，但業務物件不必跟著變形。

### 5.3 為什麼你會覺得莫名其妙（你的直覺是合理的）

你說的情況：新專案是先思考完業務才設計資料庫，所以資料表和業務概念幾乎一模一樣。這時候再抽一層，會變成：

```mermaid
flowchart LR
    S1[Schema<br/>Pydantic 收請求] --> S2[Domain Model<br/>欄位 A B C]
    S2 -->|Mapper| S3[ORM Model<br/>欄位 A B C]
    S3 --> S4[(Table<br/>欄位 A B C)]
```

**同樣的 A、B、C 欄位被寫了四遍，中間還要寫轉換程式碼。** 沒有任何東西從這層轉換得到好處。

這在 DDD 圈子裡有個名詞，叫 **Anemic Domain Model（貧血領域模型）**：只有欄位、沒有行為的 Domain Model。這被視為反模式，因為它付出了分層的成本，卻沒有換到封裝規則的好處。

### 5.4 什麼時候分開才划算

| 情況 | 是否分開 |
|---|---|
| 資料表和業務概念幾乎一對一 | **不分**，直接用 ORM Model |
| 業務物件的結構和資料表差很大（例如 Aggregate 橫跨多張表，或資料庫是歷史包袱） | 分 |
| 需要完全不連資料庫的 Domain 單元測試，且規則很多 | 可分 |
| 要換 ORM 或換資料庫 | 分 |

**本專案屬於第一種**，所以沒分是合理的。

### 5.5 折衷做法：不分 Model，但把規則抽成純函式

不需要建立 Domain Model 類別，也能得到「規則可獨立測試」的好處：

```python
# 純函式：輸入數值，輸出結果，不碰 ORM、不碰資料庫
def build_linked_goal_sync_update(*, current_balance, target_amount, current_status) -> dict: ...
```

本專案的 `app/features/finance/utils/linked_goal_sync.py` 就是這種做法（已確認該檔為純函式、無 DB）。

---

## 6. 本專案實際的架構

### 6.1 整體結構

```mermaid
flowchart TB
    REQ[HTTP Request] --> EP[Endpoint<br/>解析輸入、呼叫一個 Service 或 Use Case、包裝回應]
    EP --> SVC[Service<br/>單一功能的業務邏輯]
    EP --> UCASE[Use Case<br/>多步驟或跨功能協調]
    UCASE --> SVC
    SVC --> REPO[Repository<br/>只管 SQL，只 flush 不 commit]
    UCASE --> REPO
    REPO --> MODEL[ORM Model]
    SVC --> PURE[純函式 utils<br/>規則計算]
    MODEL --> DB[(PostgreSQL)]
```

### 6.2 功能邊界規則

```mermaid
flowchart LR
    subgraph 允許
        A1[Service] -->|可注入| A2[FileService<br/>唯一的基礎設施功能]
        A3[auth] -->|可直接依賴| A4[user]
        A5[Use Case] -->|協調| A6[多個 feature]
    end
    subgraph 禁止
        B1[business feature Service] -.-x B2[另一個 business feature Service]
    end
```

橫向 Service 依賴被禁止，跨功能協調一律走 `use_cases/`。

### 6.3 交易邊界

```mermaid
sequenceDiagram
    participant E as Endpoint
    participant U as Use Case
    participant S as Service（_uncommitted）
    participant R as Repository
    participant D as DB
    E->>U: 呼叫
    U->>U: 所有驗證與預檢
    U->>S: _xxx_uncommitted()
    S->>R: 操作
    R->>D: flush（不 commit）
    U->>S: _yyy_uncommitted()
    S->>R: 操作
    R->>D: flush
    U->>D: commit（整個請求只有一次）
```

規則：一個寫入請求最多一次 `commit()`；Repository 永遠不 commit。

### 6.4 與教科書概念的對照

| 教科書概念 | 本專案對應 | 狀態 |
|---|---|---|
| Ubiquitous Language | `CONTEXT.md` | 已做 |
| Bounded Context | `features/<name>/` + 禁止橫向依賴 | 已做 |
| Shared Kernel | `user` | 已做 |
| Architecture Decision Record | `docs/adr/` | 已做 |
| Application Service / Use Case | `use_cases/`、`_uncommitted` 模式 | 已做 |
| Unit of Work（交易邊界） | commit once 規則 | 已做（以規則而非類別實現） |
| 抽出純業務規則 | `features/finance/utils/` 等 | 已做（函式形式） |
| Repository Interface（Port） | 無，直接依賴具體 Repository | **刻意不做** |
| 獨立 Domain Model | 無，直接用 ORM Model | **刻意不做** |
| Aggregate / Entity 行為方法 | 無，規則在 Service 與純函式 | **刻意不做** |
| Domain Event | 無 | 未需要 |

---

## 7. 以記帳 Service 實際檢視：哪些是規則，哪些是技術

分析對象：`app/features/finance/services/finance_transaction_service.py`（方法名稱為準，行號會變動）。

### 7.1 規則（換框架或資料庫都不變）

| 方法 | 規則 |
|---|---|
| `_validate_create` | 非轉帳不可帶 `transfer_account_id`；轉帳必須指定且來源不等於目標；轉帳雙方幣別須相同；收入與支出必須有分類且類型相符 |
| `_stored_balance_deltas` | 收入、支出、轉帳各自如何影響哪些帳戶的餘額；調整類型直接加減 |
| `_cashflow_to_stored` | 負債帳戶的 `current_balance` 是欠款，現金流方向要反轉 |
| `_checked_stored_balance` | 餘額不可超出可儲存範圍；負債帳戶欠款不可低於零 |
| `_sync_linked_goal_status` | 餘額變動後，目標在進行中與已完成之間雙向同步 |
| `_apply_stored_deltas` | 轉帳兩端先全部預檢，通過才寫入（不會只寫一半） |

### 7.2 技術細節（與記帳規則無關）

| 內容 | 目的 |
|---|---|
| `client_uuid` 冪等檢查與 race 回查 | 離線同步 PWA，重送不可重複套用餘額 |
| `lock_accounts_for_update_ordered` | row lock，且依固定順序鎖避免死鎖 |
| `begin_nested()` savepoint | 讓唯一約束衝突可局部回復 |
| `IntegrityError` 轉業務錯誤 | 把資料庫錯誤翻成使用者看得懂的訊息 |
| `commit()` | 交易邊界 |

### 7.3 觀察

```mermaid
pie title 記帳 Service 的複雜度來源（定性）
    "技術性：併發、冪等、鎖、離線同步" : 55
    "業務規則：餘額、轉帳、負債、目標" : 45
```

（比例為定性示意，非量測。）

**這個 Service 的複雜度有一半以上是技術問題。DDD 處理的是業務規則複雜度，不處理併發與冪等。** 若硬改成完整 DDD，業務規則那一半會被放進 Entity，但鎖、savepoint、冪等這一半仍得保留，結果兩邊都要維護、更複雜。

### 7.4 唯一值得考慮的小改動（可做可不做）

`_stored_balance_deltas` 與 `_checked_stored_balance` 是純規則，卻放在 Service 類別內，因為它們需要 `FinanceAccount` ORM 物件。可以考慮改成吃純數值的函式放到 `finance/utils/`，就能不開資料庫直接測「轉帳到信用卡後餘額怎麼變」。

這是**否值得做取決於現有測試是否已覆蓋**，筆記撰寫時未確認，列為待查。

---

## 8. 物件導向封裝：什麼時候有用、什麼時候是負擔

### 8.1 為什麼會覺得詭異

- 「把邏輯封裝進物件」的文化來自 Java、C# 等「一切皆類別」的語言。
- Python 主流（尤其 FastAPI）是：**資料結構（Pydantic、dataclass、ORM）+ 函式**。
- 硬把邏輯塞進物件，會逼你回答「這個行為屬於哪個物件？」。

### 8.2 「這個物件屬於誰」是真問題，不是你不懂

以「轉帳」為例：

```mermaid
flowchart TB
    Q{轉帳規則<br/>該放哪裡？}
    Q --> A[放來源帳戶<br/>source.transfer_to target]
    Q --> B[放目標帳戶<br/>target.receive_from source]
    Q --> C[放第三者<br/>TransferService]
    A --> X[三種都說得通<br/>沒有標準答案]
    B --> X
    C --> X
```

DDD 為此發明了 Aggregate、Domain Service 等概念來裁決，但這些裁決本身就是額外的討論與學習成本。

純函式不需要回答歸屬：

```python
def calc_transfer_deltas(from_acc, to_acc, amount) -> dict[int, Decimal]: ...
```

只需要說「輸入什麼、輸出什麼」。**所以「真的共用就抽成純函式」反而避開了一個沒有標準答案的設計題。**

### 8.3 封裝真正的用途

> 物件的狀態有「不准出現的組合」，而**很多地方**都能修改它。

例如：負債帳戶欠款不可低於零。如果五個地方都能直接寫 `account.current_balance = ...`，任何一處忘了檢查就出錯。**收斂修改入口**才能保證規則不被繞過。

但注意：**收斂入口不一定要用物件。** 本專案所有餘額寫入都走 `_apply_stored_deltas`，入口已收斂，只是用 Service 私有方法而非物件方法，效果相同。

### 8.4 何時封裝有意義、何時是負擔

| 情況 | 封裝有意義？ | 原因 |
|---|---|---|
| 同一狀態有很多入口會修改，且有嚴格不變條件 | 有 | 防止規則被繞過 |
| 資料只是存取（筆記、設定、個人資料） | 無 | 沒規則可保護，只多了 getter / setter |
| 規則只用在一個地方 | 無 | 不存在散落問題 |
| 邏輯是流程編排（查 A、呼叫 B、commit） | 無 | 這是流程不是物件行為，放進物件反而看不清流程 |
| 物件同時是 ORM Model | 負擔 | 要兼顧 session、lazy loading、資料庫狀態，物件很重 |

### 8.5 AGENTS.md 已經寫下的同一個判斷

- 「`shared/` 只放純工具；抽出前先決定它屬於 Use Case 還是保持重複」
- 「寧可重複，也不要耦合兩個剛好今天長得一樣的查詢契約」

這與「不要為了共用而硬抽、硬決定歸屬」是同一個思路。

---

## 9. 決策指南：什麼時候該用什麼

### 9.1 決策流程圖

```mermaid
flowchart TD
    START[遇到架構問題] --> Q1{有沒有具體的痛？<br/>實際發生過的 bug 或困難}
    Q1 -->|沒有| STOP[不要改<br/>為用而用只會增加成本]
    Q1 -->|有| Q2{痛的類型？}
    Q2 -->|同一規則散在多處<br/>改一處漏一處| P1[把規則收斂成單一入口<br/>先試純函式，再考慮物件封裝]
    Q2 -->|業務規則難測試<br/>測試一定要開資料庫| P2[把規則抽成純函式<br/>放 feature/utils]
    Q2 -->|要換資料庫 或 掛多種入口| P3[對該依賴補 Protocol<br/>局部使用 Port and Adapter]
    Q2 -->|多人協作互相踩| P4[強化 Bounded Context 邊界<br/>與 ADR]
    Q2 -->|溝通對不上，詞彙混亂| P5[維護 CONTEXT.md 統一語言]
```

### 9.2 規模與手段對照

| 專案特徵 | 建議 |
|---|---|
| CRUD 為主、一人、規則簡單 | Layered 就夠 |
| 功能多、一人到少數人、有一些複雜規則（**本專案**） | Layered + Feature 切分 + Use Case + 純函式 + ADR |
| 規則極複雜（保險、金融清算、訂單狀態機）、多人 | 加上 DDD 戰術設計（Entity、Aggregate） |
| 預期換技術或多入口 | 加上 Clean Architecture 的 Port and Adapter |
| 多團隊、多服務 | 完整 DDD 戰略設計（Context Map）+ 服務邊界 |

### 9.3 為什麼本專案不需要完整版

| 完整 DDD / Clean 解決的問題 | 本專案現況 |
|---|---|
| 多團隊協作需要強邊界 | 單人維護 |
| 要能換資料庫或框架 | 無此需求；且 row lock、savepoint 等與 PostgreSQL 綁很深 |
| 規則複雜到沒人記得全 | 有複雜度，但已用 utils、ADR、known-design 文件管住 |
| 領域專家持續提出變更 | 自己就是領域專家 |
| 資料庫與業務概念差異大 | 新專案先想清楚才設計資料庫，兩者幾乎一對一 |

---

## 10. 想練習的話

**不要改正式專案**，為練習而改只會讓它變複雜卻沒收益。另開小專案。

適合的題材特徵：**規則多、狀態會變、規則互相影響。**

| 題材 | 可練習的規則 |
|---|---|
| 圖書館借還書 | 借閱上限、逾期罰款、預約順位、續借限制 |
| 訂單與庫存 | 訂單狀態機、庫存預扣、優惠券疊加 |
| 飯店訂房 | 日期重疊、取消政策、房型升級 |
| 信用卡帳單 | 結帳日、繳款日、最低應繳、循環利息 |

不適合：待辦清單、部落格、筆記（都是 CRUD，沒規則可建模）。

練習方法：**同一題做兩版**，第一版用現在的寫法（Service + Repository），第二版用 DDD 風格重做，比較哪裡變好、哪裡變麻煩。親身比較比讀書有效。

推薦閱讀：*Architecture Patterns with Python*（又名 Cosmic Python，線上免費），專門講 Python 版的 DDD 與 Clean Architecture，且作者本身也討論了何時不該用。

---

## 11. 與主管溝通的思路

主管推 DDD、物件導向不一定錯。他經歷的專案可能是幾十人、規則極複雜的系統，這些方法確實救過他。差別在**規模與問題類型**，不是對錯。

與其爭論「要不要用」，不如把問題變成可驗證的：

1. 「這個設計解決了我們目前哪一個**實際發生過**的問題？」
2. 「如果不做，最壞會發生什麼？」
3. 「能不能拿一個具體功能試做，比較前後的程式碼量與可讀性？」

第三點最有效，因為它把抽象爭論變成可比較的東西。若試做後確實更清楚，那就是真價值；若更麻煩，大家也看得見。

可以主動展示的事實（本專案已具備）：

- 統一語言：`CONTEXT.md`
- 邊界與依賴規則：`AGENTS.md` 的 Feature Boundaries
- 決策可追溯：`docs/adr/`
- 交易邊界單一出口：commit once 規則
- 規則抽成純函式：`finance/utils/`
- 刻意不做的事有紀錄：`docs/decisions/known-design-decisions.md`

---

## 12. 一頁速查

| 名詞 | 一句話 |
|---|---|
| Domain | 你要解決的現實問題範圍 |
| Domain 邏輯 | 與技術無關的業務規則 |
| Domain Model | 同時包含資料與規則、且不依賴資料庫的物件 |
| Anemic Domain Model | 只有資料沒有規則的 Domain Model；多一層轉換卻沒好處，視為反模式 |
| Entity | 有身分的物件 |
| Value Object | 只看值、不可變的物件 |
| Aggregate | 一組必須一起保持一致、只能從根進入修改的物件 |
| Bounded Context | 一個概念範圍，內部詞彙一致，與其他範圍少牽扯 |
| Ubiquitous Language | 工程師與業務共用的同一套詞 |
| Port / Adapter | 業務定義介面（Port），技術去實作（Adapter） |
| Use Case | 一個完整的業務動作流程 |
| 封裝 | 把狀態的修改入口收斂，保護不變條件 |
| Mapper | 在兩種模型間轉換資料的程式碼 |

**最後一句：架構是工具，不是目標。先有痛，再選工具。**
