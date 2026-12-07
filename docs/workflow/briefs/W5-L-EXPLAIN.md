# Brief: L-EXPLAIN — plain-language layer and semantic colours
**Wave:** W5a · **Provider/model:** Gemini (Antigravity, Neon) · **Role card:** `docs/workflow/roles/frontend-engineer.md` · **Branch:** `lane/L-EXPLAIN-glossary`

## Goal
The user, who holds a B.S. in statistics, found terms like "EB shrinkage" and "Kitagawa decomposition" meaningless in
context, and expects non-technical users to be lost. The user loves the Stat Lab setup and the assumptions checklist, and asked
for pop-ups that explain concepts, such as "what is a driver vs a confounding variable?" and "what does a hypothesis test do?". Build
the explanation layer that every later lane reuses (`docs/stats-audit.md` §5, D16).

## You own (edit only these)
New `frontend/src/components/explain/**` · new `frontend/src/explain/**` · `frontend/src/theme.ts` · **additive**
edits in existing components to place `Term` popovers and concept-card ⓘ buttons
(`frontend/src/components/**`, `frontend/src/charts/**`: wrap existing text only; change no data flow, layout or test
ids) · `frontend/e2e/**` only to keep it green · `docs/img/w5-explain-*.png`.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§2 the renames, §5, D16) · `AGENTS.md` · `frontend/src/theme.ts` · the existing Stat Lab and Lens components.

## Deliverables
1. **Glossary registry** (`src/explain/glossary.ts`): one entry per term with `id`, `label`, `plain` (one sentence, no
   jargon), `why` (why it matters here), `example` (with NovaCart numbers, e.g. "Alumni Pilot converted 4 of 18 sessions…"),
   and optional `technical` (the formal name, such as "Empirical-Bayes shrinkage"). Cover at least: p-value, confidence
   interval, interval on a change vs a level, percentage points vs percent, MDE, power, TOST / smallest change worth acting on,
   the three verdicts, Wilson interval, bootstrap, BH-FDR / multiple comparisons, small-sample adjusted rate (EB
   shrinkage), rate vs mix breakdown (Kitagawa), Simpson's paradox, confounder, driver, mediator, collider, adjusted
   association vs effect, VIF, Cook's distance, R², median vs mean, skewness, outlier fences, Q-Q plot, STL, changepoint,
   CUSUM, forecast interval, before/after vs randomized, evidence levels.
2. **`<Term id>`**: an inline dotted-underline term that opens a popover (hover and keyboard focus; Esc closes; accessible
   name) with `plain`, `why`, `example`, and the technical name in small print.
3. **`<ConceptCard>`** and an ⓘ button: a larger pop-over or side sheet for concepts, with a small diagram where it helps.
   Write at least: "What does a hypothesis test do?", "Driver vs confounder (with the promo × tier example)", "Why
   a before/after comparison is not an A/B test", "Rate vs mix", "What is a changepoint?", "Mean vs median for money".
   Put an ⓘ next to each Stat Lab module title and each Stat Lab input label.
4. **`<VerdictPill state>`** for `clear_change | inconclusive | no_meaningful_change | insufficient_data`. Direction is
   shown by an arrow and colour, certainty by fill (solid / outlined / grey). Each state has a one-sentence hover. Not
   wired to data yet: the W5b lanes use it.
5. **`<EvidenceBadge level>`** for `randomized | quasi_experimental | adjusted_association | descriptive`, with a hover.
6. **Semantic colours in `theme.ts`** (colourblind-safe, WCAG AA at 4.5:1 on text): slate = raw / unadjusted, indigo =
   adjusted / model, amber = caution, a blue/orange diverging pair for up and down, and grey = no meaningful change.
   Keep the existing exports working (alias the old names).
7. **Wrap terms in the current UI:** put `Term` on the technical words the UI shows today (Lens cards, blindspot
   panel, Stat Lab modules, statistical-details tabs). Use the plain names on display, with the technical name in
   the popover: "small-sample adjusted rate" for EB shrinkage, "rate vs mix breakdown" for Kitagawa.
8. **Language policy** in `src/explain/LANGUAGE.md`: associational verbs unless randomized; pp and % shown together;
   3 significant figures on cards. Later lanes follow it.

## Definition of done
- [ ] `cd frontend && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` green; `npm run test:e2e` green
- [ ] `ui-qa` at 1440 and 1024 px: popovers open and close by mouse and keyboard, don't clip at the edges, and don't
      cover the content they explain
- [ ] screenshots `docs/img/w5-explain-*.png` (a Term popover, a concept card, the verdict pills)
- [ ] Handoff per `playbooks/lane-handoff.md` with `cross-reviewer`

## Out of scope
Backend changes; changing numbers, tests or verdict logic; layout redesign (W6 L-VIZ).

## Hints
- No new dependency unless needed. If you add a popover library, note it in the handoff.
- The examples' NovaCart numbers must match what the app shows (check the running app on master).
- On Windows run `uv run python -m uvicorn` for the API. Only one Playwright browser user at a time.
