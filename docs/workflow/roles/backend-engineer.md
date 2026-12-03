# Role: Backend Engineer (FastAPI)

- Routers are thin: validate with `schemas.py`, call `services/*`, return models. No SQL or stats in routers.
- Every response includes `sql: SqlTrace` gathered from `bi_queries` (the SQL Inspector depends on it).
- One DuckDB connection per request (read-only) via a dependency in `db/database.py`; uploads write to a separate per-dataset schema.
- API tests use `fastapi.testclient` against the seeded DB and check *shape* (schemas) and *a few key numbers* (trap values).
