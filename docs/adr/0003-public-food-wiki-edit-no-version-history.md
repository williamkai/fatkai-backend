# Edit Public Catalog Items as a Wiki Without Version History

Any User with the matching catalog Module may edit a Public root directly: `FOOD_LIB` for a Public FoodItem and `EXERCISE_LIB` for a Public Exercise. The system records only `last_editor_id` as a minimal audit trail, keeps `creator_id` unchanged, and does not maintain complete edit history. Only the creator or an Admin may delete the Public root.

PATCH of a Public root is always a Wiki edit and never creates a Fork. POST creation of a FoodItem or Exercise creates or reuses a Public root and returns the User's Private Fork. Writing a DietLog or Workout Log that references a Public root also creates or reuses the User's Private Fork. Existing Private Fork scalar fields remain independent of later Wiki edits.

The current User population is very small, so full version history would be over-engineering. If a Public root is edited incorrectly, existing Private Forks whose `parent_id` references it preserve the copied scalar values that can be inspected before manually correcting the public entry. `last_editor_id` provides basic accountability.

Reconsider version history or a proposal-and-approval workflow if the User population grows substantially.
