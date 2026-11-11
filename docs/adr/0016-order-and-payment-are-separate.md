# Order and Payment Are Separate, and Reported Money Is Always Recorded

## Decision

An Order records what was bought and the amount due. A Payment is one attempt to pay an Order through the payment provider and owns the provider trade number. One Order has many Payments, because the provider requires a new trade number for every attempt, including a retry after a failure.

An Order has at most one active Payment. Starting a new Payment marks the previous one `superseded` instead of making the User wait for it to time out. The provider's payment page for a superseded Payment cannot be invalidated from our side, so a superseded Payment can still be paid.

The governing rule for the provider's inbound notification is: **what the provider reports as paid is always recorded; internal status never overrides real money.** The notification is resolved by trade number to a Payment, then applied by the Order's current status:

| Order status when the notification arrives | Result |
|---|---|
| `pending_payment` | Payment `succeeded`; Order becomes `paid`, even if that Payment was `superseded` |
| `paid` by another Payment | Payment `succeeded` and marked needing refund (Unapplied Payment); Order unchanged |
| `cancelled` or `expired` | Payment `succeeded` and marked needing refund (Unapplied Payment); Order unchanged |

A repeated success notification for a Payment already `succeeded` changes nothing and is acknowledged. A failure notification never moves a `succeeded` Payment or a `paid` Order backwards.

An unpaid Order expires 24 hours after checkout. Expiry is evaluated lazily when the Order is read or a Payment is requested; there is no background job. `paid`, `cancelled` and `expired` are final and an Order is never revived. A new Payment cannot be started in the last 30 minutes before the deadline, which keeps "paid after expiry" to the case of a provider page left open for longer than that.

Refunds are manual. An Unapplied Payment is only flagged; calling the provider's refund API is out of scope until the Shop accepts real money.

## Consequences

- One more table than an Order-equals-Payment model, plus the one-active-Payment rule to enforce when a Payment starts.
- Payment methods with an intermediate "awaiting payment" state (ATM, convenience store) fit later as Payment states without changing the Order.
- A User who pays after cancelling or after expiry must check out again and wait for a manual refund.
- An Order that is never read again keeps `pending_payment` in the database after its deadline. Every query that treats it as payable or counts it must apply the deadline, and a later background sweep can be added without a model change.
- Before real money: Admin needs a way to list Unapplied Payments, or they go unnoticed.

## Considered Options

- **Order equals Payment, one trade number on the Order (rejected)**: a failed payment forces a brand-new Order, and moving to the split model later means splitting a table with live money records and rewriting notification lookup.
- **Block a new Payment while one is pending (rejected)**: a User who closed the provider page is stuck until it times out.
- **Allow several active Payments (rejected)**: a second successful payment leaves no explicit record to refund.
- **Revive a cancelled or expired Order when money arrives (rejected)**: makes final statuses non-final, so later features such as stock reservation must handle resurrection, and it overrides a User's explicit cancellation.
- **Orders never expire (rejected)**: the Order holds a price snapshot that would stay payable indefinitely, and would hold stock forever once reservation exists.
- **Background job for expiry (rejected for now)**: the project has no general scheduler; lazy evaluation needs no new infrastructure.
