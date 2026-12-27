# SmartChef development plan

The working Flask and SQLite demo is preserved on `prototype` at 4e33cfe. Keep the root demo runnable during migration. Its example nutrition data and single local profile are for demonstration only.

## Local architecture

- Flutter calls the Django REST Framework API over JSON. Use /api/v1/ for application routes. The Android emulator reaches the host at 10.0.2.2.
- Django owns authentication, profiles, inventory, recipes, plans and meal logs. PostgreSQL stores application data. Only Django connects to the database.
- Keep recommendation and nutrition calculations in Django services. Apply exclusions before ranking. Distinguish logged intake from planned totals and show any remaining energy gap.
- Later, a separate Flask service can run image recognition and assistant inference locally. Let users confirm detected ingredients before inventory changes. Core meal planning must work when inference is offline.

## First backend milestone

1. Add the Django project under backend/ with isolated dependencies. Keep the demo on port 5003 and the new API on port 8000.
2. Add Docker Compose for API and PostgreSQL with persistent storage. Keep secrets in an ignored .env and provide placeholders in .env.example.
3. Run migrations and verify GET /health/ returns HTTP 200 with {"status":"ok"} when PostgreSQL responds and HTTP 503 when unavailable. Test both paths.
4. Verify the demo still passes its tests. Review changes before merging into main.

Cloud hosting is deferred. Local development requires no cloud account.
