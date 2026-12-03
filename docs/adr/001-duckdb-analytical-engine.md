# ADR-001: DuckDB as the in-process analytical engine

- **Status:** Accepted
- **Date:** 2026-12-03

## Context
StatLens BI runs aggregations for every chart interaction and resampling queries (permutation/bootstrap) that can touch tens of millions of rows. It must deploy as a single small container on a free or low-cost host, and it must accept user CSV/Parquet uploads.

## Decision
Use **DuckDB**, embedded in the Python API process, as the only analytical engine.

## Alternatives considered
- **PostgreSQL:** a separate server to run and pay for, row-oriented, and slower on analytical scans.
- **pandas/polars only:** fast, but drops the SQL story (SQL Inspector, governed semantic layer), which is central to the product and to the BI-engineer hiring signal.
- **SQLite:** row store; too slow for interactive aggregation and resampling.

## Consequences
- Columnar, vectorized execution gives sub-second aggregates on the demo data with no infrastructure.
- Native CSV/Parquet readers make bring-your-own-data ingestion simple.
- DuckDB allows a single writer per database file. Analytical data is read-mostly, and app metadata lives elsewhere (ADR-004).
- File-reading table functions are a security risk. Query connections must disable external access (see DESIGN.md §6.4).
