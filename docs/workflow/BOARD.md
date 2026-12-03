# BOARD — task ledger & file ownership

The orchestrator owns this file. Lane agents may only (a) flip their own row's **Status**, and
(b) append to *Contract Change Requests* and *Handoff Log*. Status values: `todo` · `ready` (deps met)
· `doing` · `review` (PR open) · `done` (merged) · `blocked`.

Provider key: **C** = Claude Code (Pro) · **G** = Gemini via Antigravity (Google AI Pro). Model is a default;
the orchestrator may override it in the brief.

## Waves
| Wave | Lanes running in parallel | Gate to the next wave |
|---|---|---|
| W0 Foundation | L-CONTRACT (C) · L-SCAFFOLD (G) | `schemas.py` + mocks + CI merged; `npm run build` and `pytest` green on master; orchestrator generates `frontend/src/api/types.ts` |
| W1 Core | L-TRAPTEST (C, short) → L-DATA (G) · L-STATS (C) · L-FE-SHELL (G) | `test_traps.py` green; stats unit tests green; dashboard renders from mocks |
| W2 Engine & Lens | L-API (C) · L-BIQ (G) · L-FE-LENS (G) · L-FE-LAB (G) | every endpoint live; UI switched from mocks to the real API |
| W3 Experience | L-CSV (C) · L-TOUR (G) · L-DOCS (G) · L-E2E (C) | Playwright E2E green on the guided tour + CSV flow |
| W4 Hardening | cross-review sweep (C⇄G) · L-POLISH (G) · release (orchestrator) | Phase 5 checklist in DESIGN.md §5 all ticked |

## Lanes
| ID | Wave | Prov / model | Owns (may edit) | Depends on | Brief | Status |
|---|---|---|---|---|---|---|
| L-CONTRACT | W0 | C / Sonnet (plan mode) | `backend/pyproject.toml`, `backend/uv.lock`, `backend/app/{__init__,schemas,main}.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `docs/contracts/**`, `.github/**` | — | `briefs/W0-L-CONTRACT.md` | doing |
| L-SCAFFOLD | W0 | G / Gemini 4 Hydrogen | `frontend/**` except `src/mocks`, `src/api/types.ts`; `docs/img/w0-shell.png` | — | `briefs/W0-L-SCAFFOLD.md` | doing |
| L-TRAPTEST | W1 | C / Sonnet | `backend/tests/test_traps.py`, `backend/tests/conftest.py` | L-CONTRACT | `briefs/W1-L-TRAPTEST.md` | todo |
| L-DATA | W1 | G / Pro | `sql/**`, `backend/app/db/**` | L-TRAPTEST | `briefs/W1-L-DATA.md` | todo |
| L-STATS | W1 | C / Sonnet | `backend/app/services/{hypothesis,modeling,timeseries,distributions,interpret}.py`, `backend/tests/test_stats_*.py` | L-CONTRACT | `briefs/W1-L-STATS.md` | todo |
| L-FE-SHELL | W1 | G / Flash | `frontend/src/components/{HeaderBar,KpiStrip,DashboardGrid,SqlDrawer}*`, `frontend/src/App.tsx`, `frontend/src/state/**` | L-SCAFFOLD | `briefs/W1-L-FE-SHELL.md` | todo |
| L-API | W2 | C / Sonnet | `backend/app/main.py`, `backend/app/routers/**`, `backend/app/services/blindspots.py`, `backend/tests/test_api_*.py` | L-DATA, L-STATS | write at W1 gate | todo |
| L-BIQ | W2 | G / Pro | `backend/app/services/bi_queries.py`, `sql/03_audit_queries.sql`, `backend/tests/test_bi_queries.py` | L-DATA | write at W1 gate | todo |
| L-FE-LENS | W2 | G / Flash | `frontend/src/components/lens/**`, `frontend/src/charts/**` | L-FE-SHELL | write at W1 gate | todo |
| L-FE-LAB | W2 | G / Flash | `frontend/src/components/StatLab/**` | L-FE-SHELL | write at W1 gate | todo |
| L-CSV | W3 | C / Sonnet | `backend/app/services/profiler.py`, `backend/app/routers/datasets.py`, `frontend/src/components/CsvUploadModal.tsx` | L-API | write at W2 gate | todo |
| L-TOUR | W3 | G / Flash | `frontend/src/components/GuidedTour.tsx`, `frontend/src/tour/**` | L-FE-LENS, L-FE-LAB | write at W2 gate | todo |
| L-DOCS | W3 | G / Pro | `README.md`, `docs/methodology.md`, `docs/architecture.md`, `docs/img/**` | W2 done | write at W2 gate | todo |
| L-E2E | W3 | C / Sonnet | `e2e/**`, `playwright.config.ts` | W2 done | write at W2 gate | todo |
| L-POLISH | W4 | G / Flash | assigned per finding | W3 done | write at W3 gate | todo |

## Contract Change Requests
| # | Lane | File | Change | Why | Decision |
|---|---|---|---|---|---|

## Handoff Log
<!-- Append one block per finished lane, via docs/workflow/playbooks/lane-handoff.md -->
