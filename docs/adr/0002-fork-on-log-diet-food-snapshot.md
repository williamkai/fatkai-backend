# DietLog Always References a Private FoodItem (Fork-on-Log)

When a DietLog is created from a Public FoodItem, the system automatically creates a Private FoodItem (Fork) for that User. Its `parent_id` references the public source and `is_public = false`. The DietLog ultimately references this Fork, never the Public FoodItem itself. A Fork is idempotent per User: an existing Fork is reused.

Public FoodItems are maintained by the community and can change over time when ingredients change or input errors are corrected. If a DietLog referenced a Public FoodItem directly, historical calorie calculations would silently change after a community edit. A Private Fork gives each User an independent copy of the scalar and nutritional fields that later public edits cannot affect.

DietLog also stores Snapshot fields such as the food name, brand, and unit. The Snapshot preserves historical calculation data even if the User deletes the Fork, and it allows batch calorie aggregation without a JOIN. The Catalog Representative Image is intentionally excluded: it is a shared live asset under [known-design §35](../decisions/known-design/files-and-uploads.md#35-public-catalog-representative-images-are-shared-live-assets), not historical nutrition evidence.

## Considered Options

- **Reference a Public FoodItem directly**: simplest implementation, but community edits would change historical records and violate immutability.
- **Fork-on-Log (chosen)**: a DietLog always references a Private Fork, preserving personal history at the cost of one copy per User and Public FoodItem.
- **Copy all food data into DietLog without a foreign key**: strongest immutability, but removes the flexibility for a User to adjust a personal Fork.
