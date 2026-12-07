# StatLens BI — Language & Explanation Policy

Applies to every Wave 5b, Wave 6, and Wave 7 lane (`docs/stats-audit.md` §5, D16).
Write for a smart, busy executive: lead with one plain sentence, put jargon in popovers,
and never overstate what the data design can prove.

---

## 1. Verbs must match the evidence level (D16)

Never use causal verbs (*caused, drove, lifted, reduced, hurt, saved*) unless the data
comes from a randomized experiment. Pair every insight with `<EvidenceBadge level="..." />`.

| Evidence level | `<EvidenceBadge level>` | Allowed verbs | Avoid |
|---|---|---|---|
| **Randomized** | `randomized` | *caused, lifted, reduced, increased, lowered* | — |
| **Quasi-experimental** (e.g. diff-in-diff with pre-trend check) | `quasi_experimental` | *was followed by a step of…, diverged from the control by…, coincided with an estimated shift of…* | *proved to cause* (unless assumptions hold and are stated) |
| **Adjusted association** (regression with controls) | `adjusted_association` | *is associated with, corresponds to, averages X lower after holding Y constant* | *caused, lowers, costs us, the effect of* (use *adjusted association*) |
| **Descriptive** (before/after, rankings, snapshots) | `descriptive` | *moved, rose, fell, differed by, coincided with, was higher among* | *caused, drove, resulted from, A/B winner* (for calendar periods) |

**Calendar comparisons:** When Group A and Group B are time periods (e.g., Oct vs. Nov),
label the comparison **Before/after (not randomized)**—never **A/B test**.

---

## 2. Percentage points (`pp`) and percent (`%`) together

Whenever reporting a change in a rate or share (conversion rate, margin %, traffic share),
always show **both** percentage points and relative percent together:

- **Good:** `−0.71 pp (−5.5%)` · `12.99% → 12.28% (−0.71 pp, −5.5%)`
- **Good:** `Paid Social share +13.9 pp (from 11.8% to 25.6%)`
- **Avoid:** `Conversion fell 5.5%` alone (ambiguous whether 12.99% → 7.49% or 12.99% → 12.28%)

---

## 3. Number precision: 3 significant figures on cards

- **KPI tiles & summary cards:** format headline numbers to **3 significant figures**
  (e.g., `12.3%`, `$66.3k`, `$121`, `−0.71 pp`, `p = 0.31`, `+170 ms`). Keep trailing
  context consistent within a pair (`13.1% → 12.7%` or `12.99% → 12.28%` where 4 digits
  are needed to show a sub-1 pp move cleanly).
- **Statistical Details tabs & CSV/SQL tables:** show full diagnostic precision (3–4
  decimal places, scientific notation below `0.0001`, honest permutation floors like
  `p < 0.001, 999 resamples`).
- Always use `tabular-nums` on numeric displays and real minus signs (`−`, U+2212) in prose.

---

## 4. Plain names on display; technical names in `<Term>`

Show the plain name in titles, tabs, legends, and cards. Wrap it in `<Term id="..." />`
so curious readers see the plain sentence, why it matters, a NovaCart example, and the
formal statistical name in small print.

| Display name (use in UI) | `<Term id>` | Technical name (in popover / Statistical Details) |
|---|---|---|
| `small-sample adjusted rate` | `eb_shrinkage` | Empirical-Bayes (Beta-Binomial) shrinkage |
| `rate vs. mix breakdown` | `kitagawa` | Kitagawa rate–mix decomposition |
| `smallest change worth acting on` | `tost` | TOST equivalence margin |
| `multiple-comparisons adjustment` | `bh_fdr` | Benjamini–Hochberg FDR (`q`-value) |
| `adjusted association` | `adjusted_association` | Covariate-adjusted regression coefficient |
| `overlap warning (VIF)` | `vif` | Variance Inflation Factor |
| `influential-row check` | `cooks_distance` | Cook's distance |
| `trend & seasonality split` | `stl` | STL decomposition |
| `running-sum shift detector` | `cusum` | CUSUM changepoint test |

---

## 5. Uncertainty vocabulary & semantic colours

Use the three-state verdict everywhere—never call an inconclusive result "Noise":

- `<VerdictPill state="clear_change" direction="up" | "down" />` — **Solid fill** (blue up / orange down) + arrow. CI excludes zero and is not entirely inside ±threshold.
- `<VerdictPill state="inconclusive" direction="up" | "down" | "neutral" />` — **Outlined** + arrow. CI spans zero and extends past ±threshold.
- `<VerdictPill state="no_meaningful_change" />` — **Grey** (`≈`). Entire CI sits inside ±threshold (TOST), even if it excludes zero.
- `<VerdictPill state="insufficient_data" />` — **Dashed amber** (`—`). Too few rows/clusters to test.

Semantic colour tokens live in `frontend/src/theme.ts` (`theme.colors.*` and `semanticColors`):
- `raw` (slate) = raw / unadjusted
- `adjusted` (indigo) = adjusted / model
- `caution` (amber) = caution / caveat
- `up` / `down` (blue / orange diverging pair) = direction only (colourblind-safe, WCAG AA ≥ 4.5:1)
- `neutral` (grey) = no meaningful change

---

## 6. Component usage for W5b–W7 lanes

```tsx
import {
  ConceptButton,
  EvidenceBadge,
  Term,
  VerdictPill,
} from '../components/explain';

// Inline glossary term (wraps plain display text)
<Term id="eb_shrinkage">small-sample adjusted rate</Term>

// Concept card ⓘ button next to a module title or input label
<ConceptButton id="driver_vs_confounder" />

// Three-state verdict pill (direction by arrow + colour, certainty by fill)
<VerdictPill state="clear_change" direction="down" detail="95% CI [−2.10 pp, −0.40 pp]" />

// Evidence-level badge on insights and model summaries
<EvidenceBadge level="adjusted_association" />
```
