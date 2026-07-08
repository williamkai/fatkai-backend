# Finance 帳戶父子階層（父帳自留餘額 + 子帳戶）

使用者可將一個邏輯銀行戶拆成「父帳戶（未分配池 + 總覽）」與多個「子帳戶」。父帳 `current_balance` 為**自有餘額**（獨立交易維護），**不是**子帳 rollup 快取。本戶總額 `family_balance = current_balance + Σ children.current_balance`。

## 核心規則

- v1 僅**一層**：`finance_accounts.parent_id` 自關聯；子帳不可再有子帳。
- **父帳與子帳皆可記帳**；父帳代表未分配資金池。
- 建立子帳：`initial_balance` 須為 0；從父撥款請另建 `POST /transactions` transfer（戶內搬家，總額不變）。
- **淨資產**：頂層帳戶用 `family_balance`；跳過子帳列（避免 double count）。
- v1 不支援信用卡／貸款父子帳；既有平鋪帳戶 opt-in、不強制遷移。
- **已有交易的帳戶可原地分割**（不封存、不新建父帳）。

## Considered Options

以下為決策討論時的**備選方案紀錄**；「信封池／虛擬分割」**從未實作**，系統中不存在此功能。

- **父帳自留餘額 + 子帳（採用）**：重用 Transaction / Transfer；分割為戶內搬家。
- **容器父帳 rollup（廢棄）**：父餘額覆寫為子加總，與父帳獨立記帳衝突。
- **信封池（單一餘額 + 虛擬分割）**：需新表與新交易語意。
- **僅 UI 分組**：無 DB 約束，無法保證 A = a1 + a2。
