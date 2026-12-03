# How StatLens BI is built: the two-provider orchestration workflow

> Setup steps: `T3_SETUP.md`. Live state: `BOARD.md`. This file is the *operating model*.

## 1. The shape

```mermaid
flowchart LR
  H([You]) -->|approve plans, merge PRs| O
  subgraph T3["T3 Code (one project, many threads)"]
    O["Orchestrator thread<br/>Claude · Sonnet<br/>(fallback: Gemini statlens-dispatch)"]
    O -->|brief + worktree| C1["Claude lanes<br/>stats · tests · API · E2E"]
    O -->|brief + worktree| G1["Gemini lanes<br/>data · UI · SQL · docs"]
    C1 -->|PR| R1{{"Gemini cross-review"}}
    G1 -->|PR| R2{{"Claude cross-review"}}
  end
  R1 & R2 --> CI[[GitHub CI<br/>ruff · pytest · build · ownership]]
  CI --> M[(master)]
  M -.->|BOARD.md, handoffs| O
```

Five principles make it work:

1. **The repo is the memory.** Briefs, the board, contracts, and handoffs live in git, and threads are disposable.
   So you can kill a long, expensive thread, swap providers mid-build, or resume next week without losing anything.
2. **Contract-first.** Wave 0 freezes the API schemas, the generated TS types, and the JSON mocks. After that,
   backend and frontend lanes never wait on each other.
3. **Exclusive file ownership.** Each lane owns disjoint paths (see BOARD.md), so parallel worktrees merge without conflicts.
   CI enforces the most important boundary, the contracts.
4. **Cross-provider checks.** The provider that writes the tests is not the one that writes the code (traps), and the
   reviewer is never the author's provider. Different models have different blind spots, which is the point of paying for two.
5. **Small, fresh threads.** One lane per thread, closed at handoff. Long threads re-send their whole context every turn,
   and that is the main way a $20 plan burns out.

## 2. Who does what

| | Claude Code (Pro) | Gemini via Antigravity (Google AI Pro) |
|---|---|---|
| Strength we lean on | Careful multi-step agentic coding, test discipline, statistical reasoning | Very large context, fast/cheap Flash tier, strong UI generation |
| Lanes | Orchestrator, L-CONTRACT, L-TRAPTEST, L-STATS, L-API (blindspot auditor), L-CSV, L-E2E | L-SCAFFOLD, L-DATA, L-FE-SHELL, L-FE-LENS, L-FE-LAB, L-BIQ, L-TOUR, L-DOCS, L-POLISH |
| Reviews | Gemini's statistics-heavy PRs (L-DATA, L-BIQ) | Everything Claude writes, plus the big UI diffs |
| Rough share of work | ~40% (the hardest, highest-leverage parts) | ~60% (the volume) |

Why Gemini gets the data generator even though it's statistical: Claude writes `test_traps.py` first, so Gemini is
calibrating against a precise, independently written target. Iterating on knobs until the tests pass is volume work.
The *judgment* about whether the statistics are right sits with Claude (the tests, plus the review).

## 3. Waves (how the PDF's 6 phases become parallel work)

| Wave | Claude (concurrent) | Gemini (concurrent) | You |
|---|---|---|---|
| **W0 Foundation** (~½ day) | L-CONTRACT: schemas, API stub, mocks, CI | L-SCAFFOLD: Vite/Tailwind/Plotly shell, theme, API client | Toolchain install, approve plans, merge |
| **W1 Core** (~1–2 days) | L-TRAPTEST (1 h) → L-STATS | L-DATA (after L-TRAPTEST) ∥ L-FE-SHELL | Merge in order: TRAPTEST → STATS/DATA → FE-SHELL |
| **W2 Engine & Lens** (~2 days) | L-API + blindspot auditor | L-BIQ ∥ L-FE-LENS ∥ L-FE-LAB | Flip the UI from mocks to the live API at the end of the wave |
| **W3 Experience** (~1–2 days) | L-CSV ∥ L-E2E | L-TOUR ∥ L-DOCS | Record the demo GIF |
| **W4 Hardening** (~1 day) | Review of Gemini's W2–W3 PRs | Review of Claude's W2–W3 PRs, L-POLISH | Final checklist (DESIGN.md §5) |

Max concurrency: **1–2 Claude threads + 2–3 Gemini threads**. More than that, and you, the merger, become the bottleneck.

## 4. The daily loop

1. **Morning (in the orchestrator thread, Claude):** run the `dispatch-lane` skill → it reads BOARD.md, writes or refreshes briefs, and starts child threads (or prints the messages for you to paste).
2. **Lanes run.** You check in only when a thread asks for plan approval or reports `review`.
3. **On each PR:** the other provider cross-reviews (the `statlens-review-pr` skill in Gemini, or the `cross-reviewer` subagent in Claude). CI must be green.
4. **You merge** (squash). The orchestrator updates the board.
5. **Wave gate:** the orchestrator runs the gate checks on master and writes the next wave's briefs.

## 5. Making the most of two $20 plans

**Claude Pro** has a 5-hour rolling session window plus a weekly cap shared with claude.ai chat.
- The 5-hour window starts with your first message. Send a trivial message early (e.g. when you wake up), so a fresh
  window opens around your main working block.
- Default to **Sonnet**. Use Opus only for plan mode on the hardest design calls (L-STATS, blindspot logic), if your plan includes it.
- Subagents spend the same quota. That's why `test-runner` is pinned to **Haiku** and only returns failures.
- `/clear` between unrelated tasks, `/compact` on long threads, `/usage` before starting a big lane. Keep CLAUDE.md/AGENTS.md short.
- Avoid using claude.ai chat for this project during build days; it draws on the same limits.

**Google AI Pro** reaches Gemini through Antigravity (T3's `antigravity-acp` provider). Gemini CLI no longer accepts AI Pro logins (since 2026-06-18). Quotas are usage-based and refresh on a rolling window; one agent turn uses several requests.
- **Flash** for UI components, fixtures, styling, and docs; **Pro** for L-DATA, L-BIQ, and reviews.
- Give it *whole-picture* tasks that exploit its 1M context: full-diff reviews, the README from the entire repo, integration audits.
- If you hit the daily cap, the orchestrator re-assigns `ready` Gemini lanes to Claude (and the reverse). Briefs are provider-neutral.

**Free capacity on neither plan:**
- **GitHub Actions CI** does the mechanical verification (lint, tests, build, ownership).
- **Gemini Code Assist for GitHub** (a free GitHub App for individuals) adds an automatic AI review on every PR,
  a third reviewer at no quota cost. Install it on `stat-bi`.
- **context7 MCP** serves current library docs (Plotly, DuckDB, FastAPI) instead of agents guessing APIs and then debugging them.

## 6. Rules for when things go wrong

| Situation | Do |
|---|---|
| A lane needs a contract change | Add a CCR row → the orchestrator accepts or rejects → if accepted, the contract change merges first, then affected lanes rebase |
| Merge conflict | Means the ownership map is wrong. Fix BOARD.md and don't hand-merge blindly |
| A trap test can't be met | The data lane files a CCR with the measured values; the orchestrator adjusts DATA_SPEC (with an ADR if it changes the story) |
| A thread is going in circles | Stop it, write what was learned into the brief's Hints, start a fresh thread (often on the other provider) |
| Provider rate-limited | Re-assign its `ready` rows; let `doing` lanes pause; resume the same worktree later in a new thread |

## 7. What makes the process itself portfolio-worthy
- `docs/workflow/` (briefs, roles, playbooks) shows you can decompose and specify work.
- The BOARD.md Handoff Log plus the PR history with cross-provider reviews give an auditable build record with measured results.
- `docs/decisions/` ADRs show the engineering judgment.
- CI with a lane-ownership guard shows process automation.
- The README's "How this was built" section ties it together (written by L-DOCS).
