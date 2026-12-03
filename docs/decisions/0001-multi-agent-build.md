# ADR-0001: Build with an orchestrator plus parallel cross-provider lanes

**Status:** accepted · **Date:** 2026-12-03

## Context
Two $20 plans (Claude Pro and Google AI Pro) each have rolling usage windows. A single agent doing the whole
build would idle one plan and hit the other's limits. The design (docs/DESIGN.md) splits cleanly into data,
statistics, API, and UI, connected by narrow interfaces.

## Decision
- **Contract-first:** W0 freezes `schemas.py`, generated TS types, and JSON mocks so the lanes don't wait on each other.
- **Lanes with exclusive file ownership**, one worktree and branch each, dispatched from a T3 Code orchestrator thread.
- **Provider allocation by strength and quota:** Claude takes correctness-critical statistics, tests, API, and E2E;
  Gemini takes the data generator (against Claude's tests), the UI, the SQL builder, the docs, and large-diff reviews.
- **Cross-provider checks:** test-writer ≠ implementer for the traps; reviewer ≠ author provider for every PR.
- **The repo is the memory:** BOARD.md, briefs, and handoffs carry state, so any thread or provider can be swapped out.

## Consequences
+ Both plans stay busy at once; a rate limit means re-assigning a row, not stopping.
+ The process itself becomes a portfolio artifact (briefs, handoffs, reviews, ADRs).
− Upfront contract work (W0) and some coordination overhead. Contract changes need a CCR.
