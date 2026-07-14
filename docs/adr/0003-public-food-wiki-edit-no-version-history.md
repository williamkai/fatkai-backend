# Edit Public FoodItems as a Wiki Without Version History

Any User with the nutrition Module may edit a Public FoodItem directly. The system records only `last_editor_id` as a minimal audit trail and does not maintain complete edit history.

The current User population is very small, so full version history would be over-engineering. If a Public FoodItem is edited incorrectly, existing Private Forks whose `parent_id` references it preserve historical values that can be inspected before manually correcting the public entry. `last_editor_id` provides basic accountability.

Reconsider version history or a proposal-and-approval workflow if the User population grows substantially.
