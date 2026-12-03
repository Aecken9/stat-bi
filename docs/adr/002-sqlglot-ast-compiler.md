# ADR-002: Generate all SQL through a sqlglot AST compiler

- **Status:** Accepted
- **Date:** 2026-12-03

## Context
SQL is generated from three user-controlled sources: Workbench viz specs, calculated-field expressions, and custom-test statistics. String templating is open to injection, hard to test, and cannot validate user expressions.

## Decision
Build every query as a **sqlglot** expression tree. Parse user expressions with sqlglot and check them against an **allow-list** of node types and functions before they reach DuckDB.

## Alternatives considered
- **String templates + parameter binding:** binding protects values but not identifiers or expressions, and the queries can't be inspected structurally.
- **An ORM / query builder (SQLAlchemy Core):** safe, but it can't parse and validate free-form user expressions, and DuckDB-specific functions are awkward.

## Consequences
- Injection-safe by construction. The allow-list is property-tested with generated hostile inputs.
- Golden tests can snapshot pretty-printed SQL, so compiler changes show up as readable diffs.
- The SQL Inspector shows exactly the SQL that ran, and sqlglot can transpile it for display in other dialects.
- The team has to learn sqlglot's expression API.
