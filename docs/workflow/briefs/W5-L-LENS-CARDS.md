# Brief: L-LENS-CARDS — Lens cards: Simpson, campaigns, trend and chip discipline
**Wave:** W5b · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/frontend-engineer.md` (+ stats-engineer.md) · **Branch:** `lane/L-LENS-CARDS-lens`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
The Lens cards are the product's showcase and both audits' main UX target: the Simpson card states certainty it hasn't
earned, campaign shrinkage pulls every campaign toward one global mean, the latency changepoint sits on the conversion
chart as if it were causal, the trend uses a dual axis, and every card stacks 2–4 chips.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/services/blindspots.py`, the `trend`, `channel` and `campaigns` builders in `backend/app/routers/charts.py`
(additive, your functions), `backend/tests/test_api_story.py` and new `backend/tests/test_lens_*.py`,
`frontend/src/components/lens/**` except `AovOverlay.tsx`, the trend, channel and campaign builders in
`frontend/src/charts/lensBuilders.ts`, those cards in `DashboardGrid.tsx` (additive), and `frontend/src/components/lens/BlindspotPanel.tsx`.
Mocks: trend, channel, campaigns and blindspots fixtures.

## Inputs (read, don't edit)
`docs/stats-audit.md` (D9–D12, D14 (cards), D15, D16) · `docs/contracts/API.md` Wave 5 pins (pins 4, 5, 10) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
1. **Simpson (channel card):** a rate vs mix **waterfall** (Q2 13.06% → +0.59 rate → −0.98 mix → Q3 12.67%) with bootstrap
   CIs, a per-channel **change** dot plot with CIs against a zero line, a sign test (6/6, p ≈ 0.03) and a CMH test. Wording:
   "conversion rose in all 6 channels", with no claim beyond the evidence. Blue/orange, not red/green.
2. **Campaigns:** hierarchical shrinkage within channel (toolkit), τ with its uncertainty, credible intervals, sorted by
   the adjusted rate in the Lens, rank intervals ("rank 1–16"), revenue per session as a second ranking, and the funnel plot
   as the default view. The T3 trap numbers (`shrunk_pct`, `shrunk_rank`) stay; the new estimate is `adjusted_pct`.
3. **Trend card:** the Aug 12 annotation becomes `kind: "related_event"` ("mobile checkout latency, related metric"), with no
   causal wording. Replace the dual axis with two stacked panels sharing the x-axis.
4. **Chip discipline:** one verdict or insight pill per card plus an "n more findings" expander.
   `comparison_window` printed in the same place on every card. `evidence_level` badge on every insight and blindspot.
5. **Blindspot panel:** causal-language pass (associational verbs), evidence badges, and plain names ("small-sample
   adjusted rate", "rate vs mix breakdown").

## Out of scope
The AOV card (L-LAB-DIST). KPI tiles (L-KPI). The What-changed brief and cross-filtering (W6).
