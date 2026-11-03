# Fatkai

A personal health tracking backend that lets users record nutrition, body metrics, workouts, and notes. Capabilities are enabled by Module and require an application and approval, which helps prevent abuse of shared data such as the food database.

## Domain Language

### Identity and Access

> **`auth` vs. `user` feature boundary**: `auth` owns identity creation and verification flows (login, logout, tokens, registration, OAuth, and email verification). `user` owns self-management and administrator operations for an existing User. `auth` is the only feature allowed to reference `user` models and repositories directly; every other feature stores only `user_id: int` as a foreign key and does not import User models.

**User**:
A person who uses Fatkai and the account principal managed by the system. Each User has one Role and a set of enabled Modules. A `username` keeps the casing the User typed, but uniqueness, login and registration conflict checks are case-insensitive (`Kai` and `kai` are the same account); email follows the same rule.
_Avoid_: Member, Account

**Role**:
A coarse-grained system identity. The only Roles are `admin` and `user`. An `admin` bypasses every Module check and can access all capabilities.
_Avoid_: Permission group

**Module**:
A capability area that must be approved by an administrator before it is enabled, such as nutrition, fitness, health, or note. A regular User must apply for a Module and receive approval before using it. An `admin` is not restricted by Modules. The Module list is stored in the JWT `active_modules` claim and validated on every request. An application's status is `PENDING`, `ACTIVE`, `REJECTED` (application denied) or `REVOKED` (revoked after being granted). An Admin revoking a `PENDING` application writes `REJECTED` and does not bump `permission_epoch` (`active_modules` did not change); revoking an `ACTIVE` grant writes `REVOKED` and follows Permission Reauth. Both `REJECTED` and `REVOKED` may be re-applied for, returning to `PENDING` with the review note cleared.
_Avoid_: Feature, Subscription, Plan

**Permission Reauth**:
When an administrator changes a User's Module, Role, or account status, `permission_epoch` increments. The User's access tokens carrying an older `perm_epoch` are rejected on their next request; the User must refresh or log in again to obtain a new token. Refreshing does not make an old access token valid again.

**Token revocation responsibilities**:
- **JTI blacklist** (`token_blacklist:{jti}`): invalidates one token after logout or refresh rotation; `permission_epoch` does not change.
- **Permission epoch** (`permission_epoch:{user_id}`): invalidates every token for that User carrying an older `perm_epoch` after a permission change.

---

### Nutrition

**FoodItem**:
One food entry in the food database. A FoodItem is either Public or Private.
_Avoid_: Food, FoodRecord

**Public FoodItem**:
A community-maintained FoodItem. Any User with the nutrition Module can create or edit it so the data can remain accurate over time.
_Avoid_: Shared food, Global food

**Private FoodItem / Fork**:
A personal copy automatically derived from a Public FoodItem. When a User creates a DietLog that references a Public FoodItem, the system automatically creates a Private FoodItem Fork for that DietLog. Later edits to the Public FoodItem's scalar and nutritional fields do not affect the Fork; the Catalog Representative Image is the explicit shared-live exception.
_Avoid_: Copy, Clone

**Public FoodItem naming rule**:
Two active Public roots may share a `name` only when they differ in Brand. Different products with the same generic name must be distinguishable, so an Admin or the import script appends a short qualifier such as `鮪魚飯糰（屏榮）` instead of relying on Manufacturer or Vendor. Names are curated for the User and are not required to match the Vendor's source name.

**DietLog**:
A record of what a User consumed during a meal or time period. It always references a Private FoodItem (Fork) and stores Snapshot fields.
_Avoid_: MealLog, FoodRecord

**MealType**:
**DietLog** 所屬的餐別，分為早餐、午餐、晚餐及點心；餐別與餐廳的精確取餐時間、預計送達區間分開。
_Avoid_: 取餐時段、Delivery Slot（用於表示飲食餐別時）

**Snapshot**:
Food name, brand, unit, and related fields copied from the associated Fork when a DietLog is created. The Snapshot preserves complete historical calculation data even if the Fork is later deleted, and it allows batch calorie aggregation without a JOIN.
_Avoid_: Denormalized fields

**Brand**:
The product's own brand, such as 味王 or 洪師父, stored as optional free text on a FoodItem. A Brand says who owns the product name; it never says where the product is sold. Using `brand` to record a store or channel (for example `全家`) is the legacy mistake ADR-0012 corrects.
_Avoid_: Store, Shop, Channel

**Food Vendor**:
A place or channel where a FoodItem can be obtained, such as 全家, 7-11, a breakfast shop, or a night-market stall. Vendors are rows in `food_vendors`, created and maintained only by an Admin, and each belongs to one Vendor Channel. A FoodItem can be sold by several Vendors through `food_vendor_items`, so a national-brand product is one FoodItem, not one per Vendor; home-cooked or unknown-source food has none. A Vendor narrows search and recommendation; a DietLog does not record it.
_Avoid_: Store, Shop, Source, Brand

**Vendor Channel**:
The persisted enum on a Food Vendor that classifies where it sits in the real world: convenience store, supermarket, restaurant, night market, home-cooked, and similar values. It lets a recommendation query narrow to "any convenience store" without naming each Vendor. Adding a Vendor needs no deployment; adding a new Vendor Channel value does.
_Avoid_: Vendor type, Source type

**Food Category**:
A system-owned classification of what a FoodItem is, such as rice roll, beverage, or snack. Categories are rows in `food_categories`, maintained only by an Admin, and a User creating or editing a Public FoodItem may choose only from existing rows. A Category is independent of Vendor: the same Category spans every Vendor, so recommendation can filter by Category alone, by Vendor Channel alone, or both. A Vendor's own labelling is preserved separately as `vendor_category_raw` and is never used for filtering.
_Avoid_: Tag, Type, Label

**Manufacturer**:
The company that produced a FoodItem, stored as optional free text (`manufacturer`) for information only. It differs from Brand and Vendor: 全家 sells it, 味王 brands it, a contract factory makes it. It is not part of product identity and not a table, because no feature filters by it. Promote it to a table only when a feature needs to query by it.
_Avoid_: Supplier, Factory, Producer

**Vendor Product Code**:
The Vendor's own identifier for a product, such as 全家 `CMNO`, stored as `vendor_product_code` on the Vendor relation. Together with the Vendor it is the stable identity of an imported FoodItem. Identity never depends on `name` or `manufacturer`, so renaming a FoodItem does not break re-import, and one Vendor product made under several registered companies is still one FoodItem.
_Avoid_: SKU, External ID

**Catalog Import**:
An Admin-only batch operation that creates, links, or updates Public FoodItems from a normalized JSON document. An item may carry `link_to_food_item_id` to attach this Vendor to an existing FoodItem instead of creating a lookalike. Vendor-specific source formats (such as the 全家 crawl output) are converted by an offline script before upload; the API never parses a Vendor's raw format. The Vendor and every Category in the payload must already exist.
_Avoid_: Sync, Seed

**Allergen**:
A food allergen declared by the source, stored as an English code in `food_items.allergens` (a text array). `NULL` means unknown, such as a User-created food, and must never be treated as safe; an empty array means the source declared no allergens. Codes come from the `Allergen` enum; the Vendor's Chinese labels are converted by the import script.
_Avoid_: Allergy tag, Warning

**Source label**:
The computed display text for where a FoodItem comes from, built from its Vendor names and Brand: no Vendor → the Brand; one Vendor → `vendor｜brand` (or one name when equal); two → `甲、乙｜brand`; three or more → `甲、乙 等N家｜brand`; neither → null. Every client uses this one rule.
_Avoid_: Display name, Title

**External Image URL**:
An absolute image URL on a Public FoodItem (`external_image_url`) that points to a Vendor-hosted picture. `image_url` resolves to the uploaded `image_file` when present, otherwise to the External Image URL. It is part of the Catalog Representative Image, so it is shared live and is not copied into a Fork Snapshot.
_Avoid_: Hotlink, Remote image

**SearchScope**:
The FoodItem／Exercise search mode: `ALL` (all Public items plus the User's Private items), `MINE` (the User's Private items plus Public roots the User created and has not yet Forked), `SMART` (the User's Private items plus Public items whose source the User has not Forked, so no source appears twice), `PUBLIC` (Public items only), or `UNUSED_PUBLIC` (Public items the User has neither Forked nor used, i.e. referenced in a Diet Log or a workout set). Both FoodItem and Exercise searches accept all five. The PWA offline mirror applies the same sets (`catalogScope.ts` in the frontend).

With `mine_first=true`, `SMART` puts only the User's Private items first; Public items follow the requested sort regardless of creator. `ALL` and `MINE` retain creator-based priority. `mine_first=false` mixes both sets under the requested sort, and `PUBLIC`／`UNUSED_PUBLIC` never apply this priority.

**Food Recommendation**:
A stateless, read-only answer to "which Vendor FoodItems should I buy to land inside these nutrient ranges". The caller supplies the Nutrient Ranges, Bundle Templates and filters; the system never reads the User's DietLogs or MealType and records nothing about the request. It returns Recommendation Bundles and a Recommendation Pool.
_Avoid_: Meal plan, Suggestion

**Recommendation Blocklist**:
A User's own list of Public FoodItems that Food Recommendation must never return to them, such as a chilled raw egg that nobody treats as a convenience-store meal. Each entry is one (User, FoodItem) pair, unique per pair. The User adds and removes entries themselves, and the list belongs to the Food Recommendation module: it needs `FOOD_RECOMMENDATION` access and does not affect food search, DietLog, or other Users. Food Recommendation reads the User's Blocklist to exclude candidates but still writes nothing; entries change only through the Blocklist's own API.
_Avoid_: Blacklist, Hidden food, Dislike list

**Nutrient Range**:
An optional lower and/or upper bound on one nutrient of a whole Bundle, in absolute units. A missing bound means unconstrained on that side; a nutrient with no range is not constrained at all. The caller converts "target ± tolerance" into a range.
_Avoid_: Target, Tolerance

**Bundle Template**:
An ordered list of Slots describing the shape of one Recommendation Bundle, such as one item, or a staple plus a beverage. Each **Slot** holds an optional Food Category filter; a Slot with no filter accepts any Category. The caller may send several Templates in one request. The system defines no built-in staple/side roles; roles exist only as the Category filters the caller chooses.
_Avoid_: Meal structure, Role

**Recommendation Bundle**:
One combination of FoodItems, one per Slot of a Bundle Template, whose summed Package Nutrition satisfies every Nutrient Range of the request.

**Recommendation Pool**:
The candidate FoodItems returned beside the Bundles for the caller to combine freely. A Pool item is not required to satisfy any Nutrient Range by itself; the caller sums the chosen items itself.

**Package Nutrition**:
A FoodItem's nutrition for the whole purchasable package: per-serving nutrition multiplied by `total_servings`. A Food Recommendation always computes and returns Package Nutrition, because a User buys the package, not a serving.
_Avoid_: Per-serving nutrition (when speaking of a recommendation)

**Purchase Quantity**:
How many packages of one FoodItem a Recommendation Bundle item asks the User to buy. It defaults to 1; the caller raises the ceiling with `max_quantity`, and the system tries more than one package only when single packages cannot fill `bundle_count` Bundles. A Bundle's summed Package Nutrition counts every purchased package, while a food card keeps showing the nutrition of one package.
_Avoid_: Servings multiplier, Portion count

---

### Restaurant Ordering

**Menu Item**:
餐廳自己定義並販售的一道餐點，例如某款便當或菜色；每份的價格與營養素（熱量、蛋白質、脂肪、碳水、鈉）由餐廳在備餐時自行核算並直接保存，不由公開 **FoodItem** 的組成換算。顧客的 **DietLog** 以這份營養素為準，不記錄用了哪些食材。
_Avoid_: FoodItem、食材組成

**訂購餐次**:
餐廳在指定日期提供的一餐，例如某日午餐或晚餐；點餐時依此選擇菜單及查看可用份數，也是自動 **DietLog** 餐別的預設來源。
_Avoid_: Delivery Slot、精確取餐時間

**餐次備料量**:
餐廳為指定日期、訂購餐次及菜色分別準備的可售份數；午餐與晚餐獨立備菜及計量，與一定時間內可完成出餐的 **Preparation Capacity** 分開。
_Avoid_: 全日共用菜色庫存、Preparation Capacity

**停止新增**:
管理者讓某個 **訂購餐次** 中的一道菜不再接受新的加入；已在購物車保留或已售的份數不受影響，顧客菜單仍列出這道菜並標示已停止供應。與 **Menu Item** 的停用不同：停用只擋這道菜再被加入訂購餐次，已在餐次中的照常販售。
_Avoid_: 停用、下架（用於表示某餐次停止販售時）

**餐次收單截止**:
餐廳為指定 **訂購餐次** 設定的最晚付款完成時間，用於確定該餐的訂單量並安排備餐。
_Avoid_: Reservation 保留時間、Group Cutoff

**可取餐區間**:
餐廳為指定 **訂購餐次** 公布的自取時間範圍，讓顧客安排到店取餐。
_Avoid_: 餐次收單截止、Delivery Slot

**無法供餐取消**:
餐廳因意外無法供應已付款的餐點時，單方面取消受影響的 **Order** 並全額退款；與顧客聯繫餐廳後經協商的取消／退費不同。
_Avoid_: 顧客取消、協商取消

**Reservation**:
購物車餐點對指定日期、**訂購餐次** 及菜色份數的暫時占用；加入成功後，該份數不再供其他人購買，移除或到期時釋放。Reservation 尚不代表已付款或已售。
_Avoid_: 已售份數、永久鎖定

**購物車**:
一位 **User** 在一個 **訂購餐次** 中暫時保留、尚未結帳的餐點；每人每個訂購餐次最多一台，整台共用一個保留到期時間，從第一份餐點加入起算，增刪修改不重設。移除最後一份時購物車結束，之後再加入是新的一台。結帳後形成一張 **Order**。
_Avoid_: Order（用於表示尚未結帳的餐點時）、Cart Item 單獨計時

**有效購物車**:
尚未到期、仍占住 **Reservation** 的 **購物車**；菜單可用量與每人上限都只計入有效購物車。過期的購物車即使狀態尚未更新，也不算有效。
_Avoid_: 以狀態欄位單獨判斷是否占用份數

**Order**:
同一日期、同一 **訂購餐次** 的一次結帳所形成的餐點集合，包含一位 **Payer** 與各份餐點的 **Meal Allocation**；跨日期或餐次形成不同 Order。
_Avoid_: 購物車、Transaction（後者表示 Finance 的資金異動）

**Payer**:
為一張 **Order** 結帳付款的 **User**，不一定是其中每份餐點的 **Meal Recipient**。
_Avoid_: 食用者、Meal Recipient（用於表示付款責任時）

**Payment**:
一張 **Order** 的一次金流付款嘗試及其結果，與 **Payer** 可選擇建立的個人 **Transaction** 分開。一張 Order 可有多筆 Payment（例如付款失敗後重新付款），只有一筆成功的 Payment 使 Order 成立；其他成功的 Payment 屬重複付款，須全額 **Refund**。
_Avoid_: Transaction（用於表示訂單收款時）

**Refund**:
對一筆 **Payment** 退還款項的金流紀錄，與原 **Payment** 對應。
_Avoid_: 刪除 Transaction（用於表示實際退款時）

**Restaurant Accounting**:
餐廳自己的資產、負債、權益、收入、費用、成本與資金流資訊，包含訂單收款、退款及後續金流撥款／銀行入帳；與 **User** 的個人 Finance 分屬不同資料與責任範圍。
_Avoid_: 個人 Finance、員工個人記帳（用於表示餐廳帳務時）

**Restaurant Revenue**:
餐廳依履行餐點交付義務所認列的銷售收入，與顧客的 **Payment** 及後續銀行實際入帳分開。
_Avoid_: 銀行實收、成功 Payment 總額（用於表示已認列收入時）

**Paid Order Amount**:
系統已確認付款成功的 **Order** 金額，用於掌握訂單銷售狀況；與已認列的 **Restaurant Revenue**、銀行實際入帳及利潤分開。
_Avoid_: 已認列營收、銀行實收、利潤

**Handover**:
餐點實際交付給 **Meal Recipient** 的事件；自取由餐廳確認，外送由 **Courier** 在送達後確認。
_Avoid_: 餐點已做好、交給 Courier（用於表示已交付給客人時）

**Fulfillment Status**:
一張 **Order** 的備餐、待取餐／配送、外送中及交付進度，與 **Payment**、**Refund** 及餐廳帳務分開追蹤。
_Avoid_: 付款狀態、退款狀態

**Courier**:
執行外送配送並確認 **Handover** 的送貨人員，是配送流程中的職責。
_Avoid_: Organizer、Payer、Role（用於表示配送職責時）

**Meal Recipient**:
一份餐點被指定歸屬的對象，可以是 **Payer**、另一位 **User**，或未綁定 **User** 的其他人；歸屬不代表對象已實際食用。
_Avoid_: Payer（用於表示餐點歸屬時）

**Meal Allocation**:
一份餐點對 **Meal Recipient** 的歸屬指定，預設歸屬 **Payer**，也可指定另一位 **User** 或未綁定 **User** 的其他人。
_Avoid_: 分帳、付款分配

**Ordering Group**:
由一位 **Organizer** 發起、讓多位 **Ordering Participant** 各自選餐的點餐群；共同選餐與形成 **Order** 結帳是不同概念。
_Avoid_: Order、ChatRoom

**Organizer**:
建立並管理一個 **Ordering Group** 的 **User**，負責邀請參與者及設定收單規則；統一付款時也擔任 **Payer**。
_Avoid_: Host（保留給 DateInvite）、Payer（用於表示點餐群管理責任時）

**Ordering Participant**:
一個 **Ordering Group** 內自行選餐的對象，可以是 **User**，或由 **Organizer** 單獨邀請的非會員。
_Avoid_: Guest（保留給 DateInvite）、Meal Recipient（用於表示點餐操作身分時）

**Delivery Slot**:
餐廳提供給點餐者選擇的預計送達區間，例如 12:00～12:20，每個區間都有對應的 **Restaurant Cutoff**。
_Avoid_: Time Slot（保留給 DateInvite）

**Preparation Capacity**:
餐廳依實際可用人手，在一段備餐時間內可完成製作及包裝的餐點量，受製作能力與 **Packing Capacity** 共同限制；外送與自取使用同一廚房時，共用這份產能。
_Avoid_: 餐次備料量、Delivery Slot（用於表示備餐能力時）

**Packing Capacity**:
負責包裝的作業單位在一段時間內可完成包裝的餐點量，是 **Preparation Capacity** 的限制之一；外送餐點可由專人或小部門負責包裝。
_Avoid_: 餐次備料量、配送能力

**Restaurant Cutoff**:
所選 **Delivery Slot** 的最晚付款完成時間，由餐廳依該時段所需的提前時間決定。
_Avoid_: Group Cutoff

**Group Cutoff**:
**Organizer** 為 **Ordering Group** 設定的固定收單截止時間，到時停止接收及修改餐點，已收集餐點的 **Reservation** 繼續保留至 **團購付款截止**。
_Avoid_: Restaurant Cutoff、閒置逾時

**團購付款截止**:
**Ordering Group** 收單後，**Organizer** 須完成付款的最晚時間；未付款的保留到期釋放，且期限不得超過適用的 **餐次收單截止** 或 **Restaurant Cutoff**。
_Avoid_: Group Cutoff、付款後退款窗口

---

### Body Metrics and Fitness

**Body Metric**:
A static health measurement such as weight, height, body-fat percentage, BMR, or TDEE (a snapshot taken from the User's profile and activity level; there is no BMI field). It belongs to the `BODY_METRIC` Module.
_Avoid_: Health record, Measurement

**Workout Log**:
A dynamic record of one User workout. It belongs to the `WORKOUT_LOG` Module.
_Avoid_: Exercise log, Training record

**Public Exercise**:
A community-maintained Exercise. Any User with the `EXERCISE_LIB` Module may edit it directly; the edit updates `last_editor_id` without changing `creator_id`. Only its creator or an Admin may delete it.
_Avoid_: Shared Exercise, Global Exercise

**Private Exercise / Fork**:
A personal Exercise automatically derived from a Public Exercise when a User creates a Workout Log. PATCH of a Public Exercise remains a Wiki edit and never creates a Fork. A Workout Log references the User's Private Exercise Fork, reusing an existing active Fork for the same Public source.
_Avoid_: Copy, Clone

**Catalog Representative Image**:
The image of a Public FoodItem or Public Exercise. It is a shared live asset, not part of a Fork's immutable Snapshot. Admin and any Ordinary User holding the catalog Module plus `FILES` can set or replace it on the Public root (Wiki-style, like other Public edits); a Fork linked to the same `FileResource` immediately sees the replacement, and the User PATCH also fills every existing Fork that has no image in the same transaction. Only the standalone `sync-forks` operation is Admin-only. A Fork's creator may instead repoint their own Fork to a new `FileResource`, leaving the shared one untouched (known-design §35).
_Avoid_: Image Snapshot, Personal Fork Image

**Library Asset**:
A `FileResource` with `purpose = library`: a static image or video an Admin uploads with no target content in mind, to be referenced later by copying its URL. Because it deliberately binds to nothing, the reference-based orphan rule would class it as an orphan, so `purpose = library` is excluded from orphan listing and from `purge_orphans` outright. The system therefore cannot know where a Library Asset's URL has been pasted: deleting one is allowed but turns every manual reference into a dead link. An Attachment (`purpose = attachment`) is the opposite case — it is expected to be referenced by a Note, FoodItem, or Exercise, and becomes an orphan when nothing references it.
_Avoid_: Media Library File, Static Asset, Permanent File

---

### Coaching

**Coach Module**:
The Module `FITNESS_COACHING` (display name 教練工具). An administrator-approved capability to give training guidance; it is not part of the default Modules. A Trainee needs no Module beyond logging in. It gates only the Coach side: issuing Coaching Invitations, and (in later batches) writing programs and reading a Trainee's Workout Logs. Revoking it pauses the Coach side only; existing Coaching Relationships are kept and the Trainee side keeps working.
_Avoid_: Trainer Role, Coach Role (Coach and Trainee are positions inside one Coaching Relationship, never a system Role)

**Coaching Invitation**:
A private, single-use, 7-day link a Coach issues to start a Coaching Relationship. It names no recipient, so whoever consents first becomes the Trainee. Only a SHA-256 hash of the token is stored; the raw token is shown once at creation, so a lost link is revoked and reissued. Status is derived, never stored: `accepted`, then `revoked`, then `expired`, otherwise `pending`. The consent text it was issued under is identified by `consent_version`. Any unknown, revoked, expired, or already-used (by someone else) token answers the same 404, so the API never reveals which case applies.
_Avoid_: Friend request, Follow, Invite code

**Coaching Relationship**:
A directed link from a Coach to a Trainee, created when the Trainee accepts a Coaching Invitation; the Coach gives no second confirmation. Many-to-many with no cap, and the same two Users may coach each other (two directed relationships). At most one active (`ended_at IS NULL`) relationship exists per directed pair. Either side may end it, and "unfollow" means the same; ending is permanent, and a new relationship needs a new invitation. A Module revocation never ends a relationship. Consent covers the Trainee's entire Workout Log history (including entries before binding), with `note` and `title` shared; Body Metrics, DietLogs, and private Notes are never shared.
_Avoid_: Friendship, Subscription, Membership

**Training Template**:
A Coach's own reusable workout plan (title, note, ordered set targets), kept in a template library only the Coach can see. Using it in a Training Program day or a Training Override *copies* its content; later edits or deletion of the template never change what was copied. A template is a Coach resource, not a Workout Log, and has no Trainee-visible form.
_Avoid_: Preset, Routine, Plan (reserved for Training Program)

**Set target**:
One planned set inside a Training Template, Training Program day, or Training Override: required `reps`, optional `weight`, `rpe`, `rest_seconds`, and a note, aligned to Workout Log set fields but never a completed result. Its Exercise must be a live Public Exercise; importing it into a Workout Log goes through the normal Fork rule, and the draft is prefill the Trainee can edit.
_Avoid_: Planned set (as a stored Workout Set), Prescription

**Training Program**:
The weekly plan one Coaching Relationship has at a time (at most one active; replacing it soft-deletes the old one). It holds up to seven days keyed by ISO weekday (Monday = 1); a weekday with no row is a rest day, and a day may carry only a note (for example cardio). It ends in effect when the relationship ends.
_Avoid_: Schedule, Cycle, Assignment

**Training Override**:
A Coach's special arrangement for one Taipei calendar date within one Coaching Relationship. It replaces the Training Program day for that date as a whole (never appended); its `note` explains why and is shown to the Trainee. At most one active per relationship and date, the date must be today or later when set, and a past one cannot be edited (it can be deleted).
_Avoid_: Exception, Special day

**Today's training**:
What a Trainee sees for a date, resolved per active Coaching Relationship: the Training Override if one exists (`source=override`), otherwise the Training Program day for that weekday (`source=program`, empty content means rest), otherwise nothing (`source=none`). Resolving it needs only login and `WORKOUT_LOG`; it never checks whether the Coach still holds the Coach Module.

---

### Note

**Note**:
A personal article or record written by a User. It can embed images and has visibility levels: `private` (owner only), `profile` (visible on the future public profile), and `public` (accessible to anyone). A non-admin User cannot set `public` directly; requesting it moves the Note to `pending` instead, and it only becomes `public` once an `admin` approves it. An `admin`'s own Notes skip review and become `public` immediately. An `admin` may reject a `pending` Note, moving it to `rejected`; editing content alone never re-triggers review — only explicitly requesting `public` again does, from either `pending` or `rejected`. Once a Note is already `public`, further content edits keep it `public` without re-review.
_Avoid_: Post, Article, Journal

**Comment**:
A remark a User leaves under a `public` Note. Any logged-in User may comment; the `NOTE` Module is not required, because a `public` Note is already readable by everyone. There is no dedicated model for a wish-board item; it is simply a `public` Note whose title/content states its purpose, so a Comment always attaches to exactly one Note through `note_id` and needs no polymorphic target. A Comment may reply to one top-level Comment through `parent_comment_id`; nesting is limited to one level, and a reply's `parent_comment_id` must reference a top-level Comment in the same Note. The system always records the real `user_id`; `is_anonymous` only controls whether the API response withholds the commenter's `user_uuid` and nickname, not whether the identity is stored. `author_uuid` (the User's public `user_uuid`, never the internal integer id) lets the client recognize its own Comments; it is `null` whenever `is_anonymous=true` so an anonymous Comment cannot be correlated across threads. The author nickname is resolved live from `UserProfile` at read time (never snapshotted), so a later nickname change is reflected on old Comments. A soft-deleted Comment stays at its original position in the thread instead of being filtered out of list queries; the API redacts it (`is_deleted=true`, `content=null`) rather than removing it, so replies under a deleted top-level Comment remain visible. A soft-deleted top-level Comment can no longer receive new replies. Only `content` is editable after creation; `is_anonymous` and `parent_comment_id` are fixed at creation time.
_Avoid_: Reply, Message

---

### Chat

**ChatRoom**:
A realtime chat room created by a User (the **Owner**, `owner_id`). Creating a room requires the `CHAT` Module, but browsing the room list or joining an existing room does not — the Module only gates who may create a room and become an Owner. A room is either **Public** (`is_public=true`, no password) or **Private** (`is_public=false`, guarded by `password_hash`); a Public room must not carry a password. Only the Owner (or an `admin`) may rename the room, change its password, or delete it. A deleted room is soft-deleted and force-disconnects every connected WebSocket.
_Avoid_: Channel, Group, Chatroom (one word)

**ChatRoomMember**:
A User's membership row in one ChatRoom, created the first time that User successfully joins (`authorize_and_join`); `created_at` doubles as the join time, so there is no separate `joined_at`. A member must set a **Display Name** (`display_name`, unique per room) before sending any message; the name is scoped to the room, not global, so the same User can use a different Display Name in a different room. **Banned** (`banned_at` not null) means the Owner (or an `admin`) removed the member from the room: a banned member cannot rejoin, read, or send messages, but the row is kept (not deleted) so history and moderation state survive; **unban** clears `banned_at` back to null and lets the member rejoin. The Owner is never a regular member subject to ban and cannot be kicked. The Owner and any `admin` bypass the Private room password and the banned check when joining (needed for moderation). A message's `display_name` is resolved live from the member's current Display Name, never snapshotted, so renaming also renames older messages.
_Avoid_: Participant, Subscriber, Kick (use Ban/Banned for the persisted state; "kick" is only the action name)

**ChatMessage**:
One message sent by a member into a ChatRoom. Only the author may edit their own message's `content`, and only within `CHAT_MESSAGE_EDIT_WINDOW_MINUTES` (60 minutes) of `created_at`; deletion has no time limit. The author or a privileged actor (Owner or `admin`) may delete a message; deletion is a soft delete that keeps the row in place in the list order rather than removing it, redacting `content` to `null` and marking `is_deleted=true` in the API response — mirroring how a soft-deleted Note Comment stays visible-but-redacted instead of disappearing from the thread.
_Avoid_: Post, Chat log

**Realtime push**:
Every state change that other connected clients must see (new/edited/deleted message, member-list change such as join/ban/unban, online-count change) is broadcast through Redis Pub/Sub to every worker process subscribed to that room's channel (`chat:{room_id}:events`), then fanned out to the room's local WebSocket connections. Kicking a member or deleting a room additionally force-disconnects the affected WebSocket(s) with a dedicated close code, distinct from the normal event broadcast. Because that disconnect is best-effort, every broadcast re-verifies each recipient's membership right before delivery (a short positive cache, never a cached denial) and closes any connection that is no longer an active member; idle connections also re-check token revocation (logout, permission change) about once a minute.
_Avoid_: Notification (this is in-room live sync, not a User-facing notification feature)

---

### Notification

**PushSubscription**:
A User's Web Push registration for one browser/PWA install, keyed uniquely by `endpoint` across the whole site. Re-subscribing the same device (key rotation) or logging into a different account on the same device overwrites the existing row's owner and keys in place; no subscription history is kept.
_Avoid_: Device, Subscriber

**Push delivery**:
Sending a payload to every subscription owned by a set of Users. Each device is delivered to independently and concurrently — a documented exception to the shared-`AsyncSession` sequential-`await` rule, since these are independent external HTTP calls that touch no database row. A per-device timeout or an expired-endpoint response (404/410) is treated as a failed delivery for that device only, never as a retryable transient error; on 404/410 the subscription is deleted immediately. This feature only delivers Web Push payloads on behalf of other features such as Chat — there is no persisted Notification model.
_Avoid_: Notification (as if it were a stored, listable domain object)

---

### Date Invite

**DateInvite**:
A dating/outing plan a User (the **Host**) creates with a set of candidate Locations and an available date/time window (`available_start_at`–`available_end_at`), plus a link `expires_at`. Status is `open` (collecting Guest Responses) or `finalized` (the Host picked one Location and one Time Slot). Soft-deleting an Invite invalidates every Guest token derived from it while preserving Guest and Response history rows. `available_end_at` must not be in the past when creating or changing the window, and while `open` the window may not be changed so that an existing Guest Response falls outside it (the Host must ask the Guest to respond again first). Guest tokens remain valid until the 30th Taipei calendar day (inclusive) after `finalized_date`; from day 31 every Guest entry point treats the link as invalid (404), while Host-side views are unaffected. Guest entry points are also unavailable while the Host account is disabled or the `DATE_INVITE` Module is globally disabled or under maintenance.
_Avoid_: Event, Date (ambiguous with a calendar date), Plan

**Guest**:
An invitee row the Host creates (`add_guest`), identified only by an unguessable `token` — a Guest has no User account of their own. Status moves `pending` -> `responded` (after submitting a Response while the Invite is `open`) -> `confirmed`/`withdrawn` (after RSVP once the Invite is `finalized`); a Guest may also withdraw directly from `pending` or `responded`. After the Invite is `finalized`, a `responded` or `confirmed` Guest cannot be removed by the Host (removal would cascade-delete their Response); `pending`/`withdrawn` Guests can still be removed and new Guests can still be added.
_Avoid_: Invitee, Attendee, Participant

**Response**:
A Guest's own preference submitted while the Invite is still `open`: either "not attending" (with an optional message) or a chosen candidate Location plus one or more Time Slots (a date and a period such as `afternoon`) that must fall inside the Invite's available window. Withdrawing clears any previously selected Location/Time Slots so they stop counting toward that candidate Location's "already chosen by a Guest" removal guard.
_Avoid_: Reply, Answer

**Finalize / RSVP**:
Finalize is the Host's one-time action that locks in one candidate Location and one Time Slot as the plan's outcome; any `responded` Guest whose Response matches that exact Location and Time Slot is auto-confirmed. RSVP is a separate action any Guest can take after finalization to confirm or withdraw attendance to the finalized plan — it is independent of what that Guest originally selected in their Response, and it is not limited by the Invite's `expires_at` (only by the finalized date having passed).
_Avoid_: Confirm (ambiguous with the auto-confirm outcome of Finalize)

**Location / DateInviteLocation**:
A `Location` is a reusable entry in the Host's personal location library (name, address, map link). A `DateInviteLocation` is the join row that makes one Location a candidate for one specific DateInvite, carrying its own custom message and display order; `is_finalized` marks the one candidate chosen at Finalize time, and that row stores a snapshot of the Location as it was at that moment (`location_snapshot`): later edits to the Location library do not change what a finalized Invite shows, while Invites finalized before snapshots existed fall back to the live Location. A Location that is still a candidate of any `open` Invite of the same Host cannot be deleted (409 listing those Invites); finalized Invites do not block deletion because they carry the snapshot. The Host may correct only the image of a finalized candidate's snapshot (`image_url` / `image_file_id`) without touching the Location library; for a legacy Invite without a snapshot, the first correction creates the snapshot from the live Location.
_Avoid_: Place, Venue

---

### Life Calculator

**Tracked Person**:
A person a User visualizes remaining lifespan for — themselves or a family member (`relation_label`, e.g. self, mother) — identified by birthday and an optional gender used to look up an average life-expectancy table; `expected_age` may be manually overridden instead of using the table default.
_Avoid_: Contact, Family member

**Life Goal**:
A personal goal a User tracks toward, optionally bound to one Tracked Person (e.g. "travel around the island with mom"). A Life Goal may be simple (status only: `not_started`/`in_progress`/`done`) or quantified (`target_quantity` + `current_quantity` + an optional unit, e.g. "learn 10,000 words"), with an optional per-tap increment (`quantity_step`) for quick progress updates.
_Avoid_: Task, Bucket-list item

---

### Finance

**Account**:
A User's real source of funds or debt, such as cash, a bank account, credit card, e-wallet, loan, or investment account. A User may own multiple Accounts. Each Account is an Asset or a Liability.

- **Asset Account** (`cash`, `bank`, `ewallet`, `savings`, `investment`): `current_balance` is the amount owned; income and inbound transfers increase it, while expenses and outbound transfers decrease it.
- **Liability Account** (`credit_card`, `loan`): `current_balance` is the amount owed, represented as a positive number. On creation, `initial_balance` is the opening debt. Credit-card expenses increase debt, while a transfer from a bank Account to the credit-card Account reduces debt.
- **Credit limit** (`credit_card_settings.credit_limit`): display metadata for the UI only. Available credit is `credit_limit - current_balance`; the backend does not enforce the limit.
- **Closing**: use the single entry point `POST /accounts/{id}/close` (`DELETE` follows the same flow). An Account with active children cannot be closed; a child Account's balance is automatically transferred back to its parent. A top-level or flat Asset may optionally transfer its balance to `transfer_to_account_id` before closing, or close without transferring. For a top-level or flat Liability, `transfer_to_account_id` may reference only another Liability Account to consolidate debt; the transfer direction is target Liability to closing Liability. It must not reference an Asset. Pay off debt first with a transfer from the payment Account to the Liability Account. After `deleted_at` is set, the Account is hidden from lists while historical Transactions remain; another Account may use the same name because it receives a new id. A historical Transaction is immutable while any participating Account is archived. The User must explicitly reactivate every participating archived Account before PATCH or DELETE; every balance mutation locks the complete owner-scoped Account graph and rejects the whole operation with Conflict if any Account is unavailable.
- **Parent and child Accounts (v1)**: `parent_id` references the parent, with only one child level supported. The parent is both a container and an unallocated balance pool. Its `current_balance` is its own balance maintained by independent Transactions, while `family_balance` is its own balance plus the sum of direct child balances. Both parent and child Accounts can receive Transactions and Transfers. A target may bind only to a Leaf Account: a flat Account without children or a child Account. A parent container with children cannot be bound.
- **Leaf Account**: an Account row with no children (`is_leaf=true`). Net worth sums `family_balance` for top-level Accounts and skips child rows to avoid double counting.

_Avoid_: Wallet, Fund

**Transaction**:
One change in funds. Its type is Income, Expense, Transfer, or Adjustment. A Transaction belongs to an Account and may carry a Category. A Transfer is represented by one Transaction: `account_id` is the source and `transfer_account_id` is the destination. Balance calculations must also include Transfers where the Account is the destination.
_Avoid_: Record, Entry

**Category**:
A User-defined income or expense classification that supports a parent/child hierarchy. A Budget targets a Category; Transactions in child Categories roll up automatically when calculating the parent Category.
_Avoid_: Tag, Type

**Budget**:
A recurring spending limit for a specific Category. Its period is Monthly or Yearly and may have a configured start day. The system compares accumulated Transaction amounts with the Budget and reports overspending. A Budget with a total limit but no per-Category items compares the total limit against all Expense Transactions in the period; with items, the total is the sum of the items' spending.
_Avoid_: Limit, Quota

**Goal**:
A savings or achievement target defined by a User, with a target amount, deadline, and status of Active, Completed, or Archived. A Goal **must** bind to one Leaf Account through the required `linked_account_id`. Progress comes directly from the Account's `current_balance`; `current_amount` is a cached value. Typical use: bind a flat Account directly, or partition a child Account and bind a dedicated savings bucket. After reaching the target, the User may keep accumulating while the Goal remains completed, increase the target amount (which can return it to active), or end tracking by archiving it.
_Implementation note_: Transaction `goal_id` and `PATCH /finance/goals/{id}/progress` were retired on 2026-07-08. See section 19 of `docs/decisions/known-design-decisions.md`.

---

### Image Transform

**Image Transform Job**:
One request by a User to convert an uploaded image with a Style, gated by the `IMAGE_TOON` Module because conversion consumes limited worker CPU. The Job stores a snapshot of the resolved Generation Params (including the actual seed), so later Style edits never change it; Jobs created before ADR-0009 have no snapshot. A Job references a source `FileResource` and, once finished, a result `FileResource`; both count as referenced, so they are never orphans. Status moves `pending` -> `succeeded` or `failed` exactly once. The worker reports when it starts a Job (`started_at`); the timeout has two stages: a Job not started within 24 hours of creation (queueing failures, lost messages, a worker that is switched off) and a started Job without a result within 1 hour are marked `failed`. Both queued and running Jobs stay `pending`. Each User may have at most 3 `pending` Jobs at a time. The first version has no push notification; the client polls the Job.
_Avoid_: Task, Conversion (as a noun for the record), Filter

**Image Transform Job deletion**:
The owner may permanently delete a `succeeded` or `failed` Job, including an admin's own Trial Run. A `pending` Job cannot be deleted or cancelled through this operation. Deletion removes the Job and its owner-owned Attachment files only when no other Note, FoodItem, Exercise, Location, or Job references them; Library Assets are preserved. Database changes commit together before disk cleanup. Late or replayed worker results never recreate a deleted Job and must preserve registered files still in use.

**Style**:
An admin-managed database row (code, name, description, active flag, sort order) holding one set of Generation Params that Users can pick when creating an Image Transform Job. Styles are soft-deleted; the code is immutable and unique among non-deleted Styles. The initial `cartoon` and `illustration` Styles are seeded by migration. See ADR-0009.
_Avoid_: Preset, Filter, Model (a Style references model files but is not one)

**Generation Params**:
The full input the worker needs for one conversion: base model filename, LoRAs with scales, prompt, negative prompt, strength, steps, guidance scale, size, seed, clip skip, and scheduler. Users may adjust only strength, steps, guidance scale, and seed within API-defined limits; everything else comes from the Style or an admin Trial Run.
_Avoid_: Settings, Config, Options (the options endpoint returns Styles and limits, not Generation Params)

**Trial Run**:
An Image Transform Job created by an admin with arbitrary valid Generation Params and no Style (`is_trial`). It is owned by the admin and appears in the admin's own Job list; it replaces server-side tuning scripts.
_Avoid_: Test Job, Preview

**Model Inventory**:
The list of `.safetensors` files the worker reports to Redis about every 60 seconds (checkpoint or LoRA, SD version, suggested trigger tags) with a TTL. A missing inventory means the worker is offline. Admin Style and Trial Run writes must reference only compatible files present in it.
_Avoid_: Model registry (models are placed on the server manually, not registered)

**Worker**:
A separate process under `workers/<name>/` that performs CPU-heavy work for the API. It never touches the database: it receives Job messages through a Redis Stream, reads and writes files in the shared `uploads` directory, and reports a result message that the API validates before persisting. See ADR-0008.
_Avoid_: Service (ambiguous with the Service layer), Microservice, Uvicorn worker (a different concept — one of the API's own processes)

---

## Resolved Ambiguities

~~**GoalType vs. Goal (naming conflict)**~~ **Resolved on 2026-05-28**:
`GoalType` in `shared/constants.py` was renamed to `BodyGoalType` (`cut`, `maintain`, `bulk`) to represent body-composition and nutrition goals. The savings target in the Finance feature remains `FinanceGoal`. The rename was applied to every model, schema, use case, and test; frontend types must stay synchronized.

---

## Architecture Boundary Notes

- `app/shared/` contains only pure utilities such as `BaseRepository`, `AutoSchema`, constants, security helpers, and types. It contains no business logic. When logic is used in many places, first decide whether it belongs in a use case or should remain duplicated; do not move it to `shared/` automatically.
- A pure calculation helper within one feature may live in `feature/utils.py` for a single file or `feature/utils/` for multiple semantic modules. Choose one organization within that feature. Hard constraint: another feature must not import it. Cross-feature coordination belongs in `use_cases/`; a use case may legally read a feature helper. Only genuinely cross-domain utilities should be considered for `app/shared/`, after deciding whether duplication or a use case is more appropriate.
- `app/features/<name>/use_cases/` contains complex multi-step logic within one feature.
- `app/use_cases/` coordinates multiple features.
- `auth` is the only feature allowed to reference `user` feature models and repositories directly. Every other feature uses only a `user_id: int` foreign key.
- `file` is the only Infrastructure Feature, and any service may inject `FileService`.

---

## Example Conversations

> **Developer**: "I want Users to search Public FoodItems."
> **Domain expert**: "Does the User have the nutrition Module? Without it, the Module guard blocks the request."
>
> **Developer**: "Which food_item_id should a new DietLog reference?"
> **Domain expert**: "Always a Private FoodItem (Fork). If the User does not have a Fork for that Public FoodItem yet, create one first."
>
> **開發者**：「甲付款買三份餐，是否三份都屬於甲？」
> **領域專家**：「甲是 Payer；Meal Allocation 可以把三份分別指定給甲、另一位 User 乙，以及未綁定 User 的其他人。付款責任與餐點歸屬分開。」
>
> **開發者**：「大家在 Ordering Group 各自選餐，是否也必須各自付款？」
> **領域專家**：「Ordering Participant 表示點餐身分；統一付款時由 Organizer 擔任 Payer。共同選餐與付款方式分開決定。」
>
> **Developer**: "Does an Admin need to apply for the nutrition Module?"
> **Domain expert**: "No. A User with the admin Role bypasses every Module check."
>
> **Developer**: "I revoked a User's fitness Module. Does access stop immediately?"
> **Domain expert**: "Yes. The next request rejects the stale permission epoch. The User must refresh or log in again, and the old access token remains invalid even after a successful refresh."
