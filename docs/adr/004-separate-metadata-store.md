# ADR-004: Separate analytical store (DuckDB) from app metadata (SQLite)

- **Status:** Accepted
- **Date:** 2026-12-03

## Context
The app stores two kinds of data. **Analytical data** (NovaCart, uploads) is large, columnar, and read-mostly. **App metadata** (workbooks, custom test definitions, model registry, analysis ledger) is small, transactional, and written often by concurrent requests.

## Decision
Keep analytical data in **DuckDB** (a read-only demo database plus per-session workspaces). Keep app metadata in **SQLite** via SQLModel.

## Alternatives considered
- **Everything in one DuckDB file:** single-writer contention between analytical attaches and frequent small metadata writes, and it mixes OLAP and OLTP concerns.
- **PostgreSQL for metadata:** more infrastructure than a single-container demo needs.

## Consequences
- Each store fits its workload: the demo DuckDB can be mounted read-only and shared, while SQLite handles small concurrent writes.
- Two connection managers to maintain.
- Moving to multi-user later means swapping SQLite for Postgres behind the same repository layer.
