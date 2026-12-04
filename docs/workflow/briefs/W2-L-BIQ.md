# Brief: L-BIQ — governed BI query layer
**Wave:** W2 · **Provider/model:** Gemini 4 Neon (Antigravity) · **Role card:** `roles/data-engineer.md` · **Branch:** `lane/L-BIQ-queries`

## Goal
Every number the API returns comes from one parameterized, filter-aware SQL layer over the semantic views,
and each query hands back its SQL so the SQL Inspector can show it. L-API (dispatched after you merge)
builds every endpoint on this module, so its interface is your main product.

## You own (edit only these)
- `backend/app/services/bi_queries.py`
- `sql/03_audit_queries.sql`
- `backend/tests/test_bi_queries.py`
- `sql/02_semantic_views.sql`: **additive only** (new views or new columns); never change or drop a column `backend/tests/test_traps.py` reads.

## Inputs (read, don't edit)
`AGENTS.md` · `docs/contracts/API.md` (read "Wave 2 pins" closely) · `docs/contracts/DATA_SPEC.md` ·
`backend/app/db/database.py` (`get_conn`, `db_session`) · `backend/app/schemas.py` (`Filters`, `SqlTraceEntry`) ·
`sql/02_semantic_views.sql` (`vw_sessions` is the session-grain view for filtered queries) ·
`frontend/src/mocks/*.json` (the shapes L-API must produce; your frames must carry what they need) ·
`backend/app/services/*.py` (the stats engines L-API will feed with your frames).

## Deliverables
1. `bi_queries.py`, pure functions, no FastAPI imports:
   - A result type `QueryResult(frame: pandas.DataFrame, trace: list[dict])`, where each trace entry is
     `{"label", "sql", "params"}` (matches `SqlTraceEntry`). `sql` is the exact text executed, with `?` placeholders.
   - One filter builder that turns a `Filters`-like object (attributes `date_from, date_to, channels,
     regions, devices, tiers`; accept `schemas.Filters`) into a `WHERE` fragment plus params. Empty lists mean "all".
   - Functions taking `(conn, filters, ...)` that cover everything L-API needs. At minimum:
     | Need | Grain / columns (you choose names; document them in docstrings) |
     |---|---|
     | filter options | distinct channels, regions, devices, tiers; min/max date |
     | dataset row counts | per base table |
     | KPI inputs | per month: sessions, orders, revenue, net margin; per-order values for any two named months (for CIs and tests) |
     | trend chart | per month: sessions, orders, conversion_pct, revenue, aov |
     | daily series | per day for one metric from the timeseries vocabulary in API.md, optional device split |
     | channel chart | per channel × quarter: sessions, orders, spend (and the overall row) |
     | campaigns chart | per campaign: id, name, channel, start/end, sessions, orders, spend, revenue |
     | AOV chart | per quarter: orders, revenue, mean and median order value; per-order values per quarter with `is_wholesale`; promo vs non-promo customers: customers, orders, mean LTV, mean net margin |
     | Stat Lab cohorts | session-grain and order-grain frames restricted to the columns in API.md "Stat Lab vocabulary" (plus month, quarter, campaign_name, promo flag, tenure_days, tier) |
     | blindspot audit | whatever L-API's blindspot rules need beyond the above, as named queries in `sql/03_audit_queries.sql` loaded by `bi_queries` |
   - Identifiers (metric, column, group_by names) come only from **whitelists** in the module. Values only
     ever go through `?` params. No f-string interpolation of anything user-supplied.
2. `sql/03_audit_queries.sql`: named, parameterized audit queries (a simple `-- name: <id>` header per query is fine).
3. `test_bi_queries.py`: tests on the seeded DB (reuse the `novacart` / `novacart_path` fixtures in `backend/tests/conftest.py`).
   Assert actual numbers: default-filter totals equal the DATA_SPEC view totals; monthly sums equal the
   channel × month sums; a channel filter and a device filter each change the totals and still reconcile;
   unknown filter values give empty frames, not errors; every `trace` entry's `sql` re-executes with its
   `params` and returns the same rows; an injection attempt in a filter value is treated as data;
   a non-whitelisted metric raises `ValueError`.

## Definition of done
- [ ] `cd backend && uv run pytest -q` green (traps included, none skipped); `uv run ruff check .` and `uv run ruff format --check .` clean
- [ ] Every function L-API needs exists and is documented (columns, units: percent in percent, money in USD)
- [ ] Handoff (`playbooks/lane-handoff.md`) lists the public functions with one line each, and the default-filter numbers they return for 2026-10 vs 2026-11 and Q2 vs Q3

## Out of scope
- Routers, endpoints, statistics, blindspot rules (L-API). Uploaded CSV datasets (Wave 3, L-CSV).
- Editing `backend/app/db/**`, `schemas.py`, contracts, or the stats services. If you need a change there, add a Contract Change Request row in BOARD.md.

## Hints
- `vw_sessions` is the only view that carries every filter dimension. Order-grain filters can join through it.
- Keep queries per endpoint small in number: the SQL Inspector shows all of them.
- DuckDB `read_only` connections from `get_conn` cannot touch the filesystem; load `03_audit_queries.sql` with Python, not with DuckDB.
