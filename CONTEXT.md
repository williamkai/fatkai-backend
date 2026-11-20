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

### Shop

**Shop**:
The capability through which Fatkai sells Products. It is the one business capability not enabled by a Module: anyone may browse, and any logged-in User may check out. See ADR-0015.
_Avoid_: Store, Mall, Restaurant

**Product**:
One page of the Shop that presents something for sale, such as "baseball cap". A Product belongs to exactly one Product Category and has one or more Product Variants; a visitor always buys a Product Variant, never the Product itself, so a Product has no price of its own. Only an Admin creates, edits or deletes Products. A Product may have several images in a chosen order; the first is its cover, and one image may be used by several Products. A Product is either Listed (visible) or Unlisted (temporarily not sold, may be listed again); deleting a Product is separate and permanent, and never affects past Orders.
_Avoid_: Item, Goods, FoodItem (a Nutrition term), Merchandise

**Product Variant**:
One purchasable form of a Product, such as "blue" or "large", with its own name and price in whole New Taiwan dollars. A Product with nothing to choose still has exactly one Product Variant. A Product Variant is Listed or Unlisted on its own and can be bought only while both it and its Product are Listed; there is no stock quantity, so an Admin unlists a Product Variant that is sold out. Checkout fails as a whole, naming the Product Variant, when any one in it cannot be bought.
_Avoid_: SKU, Spec, Option, Model

**Product Category**:
A system-owned, single-level classification of Products used for browsing and filtering. Only an Admin maintains Product Categories, and a Product may choose only from existing ones. It carries no per-category attributes and does not determine how a Product is shipped.
_Avoid_: Category (a Finance term), Food Category (a Nutrition term), Tag, Type

**Order**:
The result of one checkout by a User: which Products were bought, in what quantities, where and how they are delivered, and the amount due (Product subtotal plus shipping fee, in whole New Taiwan dollars). An Order has a unique human-facing order number, separate from its database id, and is a permanent record. An Order may have several Payments over its life. Its payment status is `pending_payment`, `paid`, `cancelled` (the User cancelled it before paying) or `expired` (the payment deadline of 24 hours after checkout passed). `paid`, `cancelled` and `expired` are final: a cancelled or expired Order never becomes payable or paid again. A new Payment cannot be started in the last 30 minutes before the deadline. Fulfilment is tracked separately as `unfulfilled`, `shipped` or `completed`, with an optional tracking number and shipped-at time.
_Avoid_: Transaction (a Finance term), Purchase, Cart

**Shipping Address**:
A recipient name and phone with either a home delivery address (postal code, city, district and address line) or a saved convenience store (brand, ECPay logistics map store id, name and address) that a User saves for reuse at checkout. A User may keep several, with at most one default per kind among those not deleted. An Order stores its own copy of the chosen Shipping Address, so editing or deleting the saved one never changes a past Order.
_Avoid_: Address book entry, Location (a Date Invite term), Recipient

**Shipping Method**:
A way of delivering an Order, maintained only by an Admin: home delivery or convenience-store pickup. A pickup Shipping Method names its store brand (7-ELEVEN, FamilyMart, Hi-Life or OK). Each has a fixed fee and an optional free-shipping threshold in whole New Taiwan dollars: reaching the threshold with the Product subtotal makes the fee zero; no threshold means never free. Every Shipping Method applies to every Product, and an Order has exactly one. An Order stores its own copy of the method's name, kind, store brand and charged fee as they were at checkout.
_Avoid_: Delivery option, Logistics, Carrier

**Order Line**:
One row of an Order: a Product Variant, its quantity, and the Product name, Product Variant name and unit price as they were at checkout. An Order Line never changes when the Product or Product Variant is later renamed, repriced, unlisted or deleted.
_Avoid_: Order Item, Item, Snapshot (a Nutrition term)

**Cart**:
The Product Variants and quantities a visitor intends to buy, before checkout. It exists only on the visitor's device, needs no login, and holds no prices: current names, prices and Listed state are always asked from the Shop. Checkout turns a Cart into an Order, and fails when the total the visitor was shown differs from the total calculated at that moment.
_Avoid_: Basket, Order (an Order exists only after checkout)

**Payment**:
One attempt to pay for an Order through the payment provider, identified by its own provider trade number. A failed or abandoned Payment does not end the Order; the User may start another Payment for the same Order. An Order has at most one active Payment: starting a new one supersedes the previous one. Its status is `pending`, `succeeded`, `failed` or `superseded`. What the payment provider reports as paid is always recorded, even for a superseded Payment: it pays the Order if the Order is still `pending_payment` and the reported amount matches, otherwise it is an Unapplied Payment.
_Avoid_: Transaction (a Finance term), Charge, Trade

**Unapplied Payment**:
A Payment the provider reports as paid that could not pay its Order, because the Order was already `paid` by another Payment, or was `cancelled` or `expired`, or because the reported amount differs from the amount that Payment was started for. It never changes the Order and is marked as needing a refund, which an Admin handles manually.
_Avoid_: Duplicate payment (covers only one of the causes), Double charge, Overpayment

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
- Calls to third-party services live in `app/integrations/<vendor>/`, which translates wire formats and holds no business rules; Services, Use Cases and guards may inject its clients (ADR-0017).

---

## Example Conversations

> **Developer**: "I want Users to search Public FoodItems."
> **Domain expert**: "Does the User have the nutrition Module? Without it, the Module guard blocks the request."
>
> **Developer**: "Which food_item_id should a new DietLog reference?"
> **Domain expert**: "Always a Private FoodItem (Fork). If the User does not have a Fork for that Public FoodItem yet, create one first."
>
> **Developer**: "Does an Admin need to apply for the nutrition Module?"
> **Domain expert**: "No. A User with the admin Role bypasses every Module check."
>
> **Developer**: "I revoked a User's fitness Module. Does access stop immediately?"
> **Domain expert**: "Yes. The next request rejects the stale permission epoch. The User must refresh or log in again, and the old access token remains invalid even after a successful refresh."
