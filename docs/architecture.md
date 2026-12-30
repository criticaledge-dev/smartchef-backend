# SmartChef architecture

The working Flask and SQLite demo is preserved on `prototype` at 4e33cfe. Keep the root demo runnable during migration. Its example nutrition data and single local profile are for demonstration only.

## Local architecture

- The Django REST Framework API serves JSON under /api/v1/ on host loopback port 8000. A future Flutter client can use 10.0.2.2 from the Android emulator.
- PostgreSQL 17 is private to Compose. The API image copies backend sources at build time. Rebuild after changes. Run migrations and seed_ingredients as described in the README.
- accounts handles JWT rotation and blacklisting. Personal requests use the authenticated account. profiles owns physical goals, weight history, dietary choices, kitchen preferences and meal times. ingredients provides a read-only catalog.
- nutrition computes energy, targets, macros, training weeks and meal shares. Profile, dietary and settings writes capture changed calculation inputs in the same transaction. Account locks serialize snapshot creation. GET requests compute current plans without persisting them.
- Water entries use per-account request keys and dated goals. Daily aggregation uses Django local dates. Nutrient references use planned energy. Intake stays unknown until a provider supplies measured totals.
- recipes serves system recipes and private, owner-scoped recipes. Inventory, food logs and ranking remain future work.
- Keep recommendation and nutrition calculations in Django services. Apply exclusions before ranking. Distinguish logged intake from planned totals and show any remaining energy gap.
- Later, a separate Flask service can run image recognition and assistant inference locally. Let users confirm detected ingredients before inventory changes. Core meal planning must work when inference is offline.

## Ingredient catalog

Dietary choices still point to the original Ingredient primary key. Each food
can have one category and one optional nutrition record with an external
source identity. Preparation variants have distinct keys. The offline importer
reads a local archive and writes PostgreSQL in one transaction. The API
requires neither network access nor the archive at runtime. Translations,
aliases and recipe lines share the same local key.
See [data sources](food-data-sources.md).

## Recipes

Recipe UUIDs identify menu selections. The system seed derives stable UUIDs
from recipe keys and resolves USDA references against the local catalog.
User recipes require an owner. Only the owner can edit or deactivate them.
The database enforces mutually exclusive system and user ownership.

RecipeIngredient points to one specific preparation variant. Grams refer
to the entire line for the default yield. Unknown conversions stay null.
RecipeStep links to lines in the same recipe by validated position, allowing
one ingredient to appear in multiple groups. Nested writes lock the parent
on update and commit together. Reads prefetch equipment and detail collections.
Cuisine and equipment reuse profile catalogs. Meal types, categories and tags
are PostgreSQL arrays. Bilingual text is stored on recipes and steps.

The examples use [FoodSafety.gov cooking temperatures](https://www.foodsafety.gov/food-safety-charts/safe-minimum-internal-temperatures)
for chicken and egg dishes. Oven settings are separate from internal temperatures.

## Verification

The demo uses port 5003. The API exposes GET /health/ with HTTP 200 for a successful PostgreSQL probe and 503 on connection failure. See the [Phase 4 audit](phase-4-audit.md) for test coverage and limitations.

Cloud hosting is deferred. Local development requires no cloud account.
