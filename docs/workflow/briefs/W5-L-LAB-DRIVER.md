# Brief: L-LAB-DRIVER — Driver & Confounding without causal overreach
**Wave:** W5b · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ frontend-engineer.md) · **Branch:** `lane/L-LAB-DRIVER-regression`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
The promo reversal (naive +$6.47, adjusted −$41.41) is the product's best demo, but both audits show the conclusion
overreaches. The adjusted estimate exceeds a 20% code's face value, the model conditions on purchase, wholesale leverage is
uncontrolled, and the UI says "use the adjusted estimate". Keep the demo; make it honest and diagnosable.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/services/modeling.py`, the regression handler and options in `backend/app/routers/statlab.py` (additive),
`backend/tests/test_stats_modeling*.py` and the regression cases in `test_api_statlab*.py`,
`frontend/src/components/StatLab/RegressionModule.tsx`. Mocks: regression fixtures.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§4.2 and D16) · `docs/contracts/API.md` Wave 5 pins (pin 7) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
0. **Investigate first** and report in the handoff: why is −$41.41 larger than the discount's face value (about $26)?
   Test wholesale leverage (refit without it), a promo × tier interaction, the outcome definition, and whether it comes from
   the generator. **The trap numbers stay** (user): if it is the generator, handle it in wording and diagnostics, not data.
1. **Wording:** `wording = "adjusted association"`. Remove "Use the adjusted estimate" advice; recommend a randomized
   holdout to settle it. `evidence_level = adjusted_association`.
2. **Sensitivity rows:** main, robust (Huber), without wholesale, and per-customer outcome (zeros included) where
   available. Each shows the treatment estimate and CI, in a compact table and a dot plot.
3. **Diagnostics:** E-value (estimate and CI limit), `treatment_vif` with an overlap warning when it is high (stats-audit
   §4.2: VIF 3.49 means R² of about 71%), GVIF scale for factors, `rows_dropped`, influence (Cook's distance top rows and a
   plot), `plausibility_warning` when |effect| exceeds a sane bound, `control_warnings` for post-treatment controls (UI:
   a role per control, before or after treatment, defaulting to before), and customer-clustered SEs.
4. **Display:** standardized coefficients toggle (per 2 SD) so `tenure_days` is readable; R² moved out of the headline into
   details; a love plot (standardized mean differences before and after adjustment) if time allows.
5. Keep the driver vs confounder explanation front and centre (ConceptButton exists).

## Out of scope
Propensity weighting or AIPW, heterogeneous effects (W6+). Changing `sql/` or the generator.
