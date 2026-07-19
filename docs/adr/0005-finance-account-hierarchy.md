# Finance Account Hierarchy with Parent-Owned Balances and Child Accounts

A User can divide one logical bank account into a parent Account, which provides an unallocated pool and summary, and multiple child Accounts. The parent's `current_balance` is its **own balance**, maintained by independent Transactions; it is not a cached rollup of child balances. The family's total is `family_balance = current_balance + sum(children.current_balance)`.

## Core Rules

- v1 supports **one level only** through the self-referencing `finance_accounts.parent_id`; a child cannot have children.
- **Both parent and child Accounts can receive Transactions**. The parent represents unallocated funds.
- A new child must have `initial_balance = 0`. Allocate funds from the parent through a separate `POST /transactions` Transfer, which moves funds internally without changing the family total.
- **Net worth** uses `family_balance` for top-level Accounts and skips child rows to avoid double counting.
- v1 does not support parent/child credit-card or loan Accounts. Existing flat Accounts opt in and require no forced migration.
- An Account with existing Transactions may be partitioned in place without closing it or creating a new parent.
- Historical Transactions remain readable after closing, but are immutable while any participating Account is archived. Mutation requires explicitly reactivating every participating Account first and locking the complete owner-scoped Account graph.

## Considered Options

These options record the decision discussion. The envelope pool or virtual partition model **was never implemented** and does not exist in the system.

- **Parent-owned balance plus child Accounts (chosen)**: reuses Transaction and Transfer semantics; partitioning is an internal Transfer.
- **Container parent with rollup balance (rejected)**: overwrites the parent balance with the child sum and conflicts with independent Transactions on the parent.
- **Envelope pool with one balance and virtual partitions**: requires new tables and new Transaction semantics.
- **UI grouping only**: has no database constraint and cannot guarantee that A equals a1 plus a2.
