import type { ConceptDiagramId } from '../../explain/concepts';
import { semanticColors, theme } from '../../theme';

export function ConceptDiagram({ id }: { id: ConceptDiagramId }) {
  const c = theme.colors;
  const s = semanticColors;

  switch (id) {
    case 'hypothesis_test':
      return (
        <svg
          role="img"
          aria-label="Diagram comparing a clear change interval outside zero against an inconclusive interval crossing zero"
          viewBox="0 0 360 112"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          {/* Zero reference line */}
          <line
            x1="180"
            y1="14"
            x2="180"
            y2="96"
            stroke={c.textMuted}
            strokeWidth="1.25"
            strokeDasharray="3 3"
          />
          <text
            x="180"
            y="107"
            textAnchor="middle"
            fontSize="9.5"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            0 (no change)
          </text>

          {/* Row 1: Clear change */}
          <text
            x="12"
            y="34"
            fontSize="10"
            fontWeight="600"
            fill={s.up.fg}
            fontFamily={theme.typography.fontSans}
          >
            Clear change
          </text>
          <line
            x1="196"
            y1="30"
            x2="294"
            y2="30"
            stroke={s.up.fg}
            strokeWidth="3"
            strokeLinecap="round"
          />
          <circle cx="245" cy="30" r="5" fill={s.up.fg} />
          <text
            x="302"
            y="34"
            fontSize="9"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            excludes 0
          </text>

          {/* Row 2: Inconclusive */}
          <text
            x="12"
            y="60"
            fontSize="10"
            fontWeight="600"
            fill={s.down.fg}
            fontFamily={theme.typography.fontSans}
          >
            Inconclusive
          </text>
          <line
            x1="120"
            y1="56"
            x2="215"
            y2="56"
            stroke={s.down.fg}
            strokeWidth="2.5"
            strokeLinecap="round"
          />
          <circle
            cx="158"
            cy="56"
            r="4.5"
            fill={c.surface}
            stroke={s.down.fg}
            strokeWidth="2"
          />
          <text
            x="224"
            y="60"
            fontSize="9"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            spans 0 (Nov −0.71 pp)
          </text>

          {/* Row 3: No meaningful change */}
          <rect
            x="155"
            y="72"
            width="50"
            height="18"
            rx="3"
            fill={s.neutral.bg}
            stroke={s.neutral.border}
            strokeDasharray="2 2"
          />
          <text
            x="12"
            y="84"
            fontSize="10"
            fontWeight="600"
            fill={s.neutral.fg}
            fontFamily={theme.typography.fontSans}
          >
            No meaningful
          </text>
          <line
            x1="164"
            y1="81"
            x2="196"
            y2="81"
            stroke={s.neutral.fg}
            strokeWidth="2.5"
            strokeLinecap="round"
          />
          <circle cx="180" cy="81" r="4" fill={s.neutral.fg} />
          <text
            x="212"
            y="84"
            fontSize="9"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            inside ±threshold
          </text>
        </svg>
      );

    case 'driver_vs_confounder':
      return (
        <svg
          role="img"
          aria-label="Causal triangle showing Customer Tier confounding SAVE20 promo usage and net margin"
          viewBox="0 0 360 128"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          <defs>
            <marker
              id="sl-arrow-caution"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill={s.caution.fg} />
            </marker>
            <marker
              id="sl-arrow-adjusted"
              viewBox="0 0 10 10"
              refX="8"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1 L 10 5 L 0 9 z" fill={s.adjusted.fg} />
            </marker>
          </defs>

          {/* Confounder node (top) */}
          <rect
            x="110"
            y="10"
            width="140"
            height="30"
            rx="6"
            fill={s.caution.bg}
            stroke={s.caution.fg}
            strokeWidth="1.5"
          />
          <text
            x="180"
            y="23"
            textAnchor="middle"
            fontSize="10"
            fontWeight="700"
            fill={s.caution.fg}
            fontFamily={theme.typography.fontSans}
          >
            Confounder: Customer Tier
          </text>
          <text
            x="180"
            y="34"
            textAnchor="middle"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            VIP = 64.4% promo vs. Std 6.0%
          </text>

          {/* Driver node (bottom left) */}
          <rect
            x="14"
            y="84"
            width="122"
            height="32"
            rx="6"
            fill={s.adjusted.bg}
            stroke={s.adjusted.fg}
            strokeWidth="1.5"
          />
          <text
            x="75"
            y="98"
            textAnchor="middle"
            fontSize="10"
            fontWeight="700"
            fill={s.adjusted.fg}
            fontFamily={theme.typography.fontSans}
          >
            Driver: SAVE20
          </text>
          <text
            x="75"
            y="109"
            textAnchor="middle"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            20% discount code
          </text>

          {/* Outcome node (bottom right) */}
          <rect
            x="224"
            y="84"
            width="122"
            height="32"
            rx="6"
            fill={c.surface}
            stroke={c.borderStrong}
            strokeWidth="1.5"
          />
          <text
            x="285"
            y="98"
            textAnchor="middle"
            fontSize="10"
            fontWeight="700"
            fill={c.textPrimary}
            fontFamily={theme.typography.fontSans}
          >
            Outcome: Net Margin
          </text>
          <text
            x="285"
            y="109"
            textAnchor="middle"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            $ per order
          </text>

          {/* Confounder -> Driver */}
          <line
            x1="145"
            y1="40"
            x2="92"
            y2="82"
            stroke={s.caution.fg}
            strokeWidth="1.5"
            markerEnd="url(#sl-arrow-caution)"
          />
          <text
            x="84"
            y="62"
            fontSize="8.5"
            fill={s.caution.fg}
            fontFamily={theme.typography.fontSans}
          >
            uses code
          </text>

          {/* Confounder -> Outcome */}
          <line
            x1="215"
            y1="40"
            x2="268"
            y2="82"
            stroke={s.caution.fg}
            strokeWidth="1.5"
            markerEnd="url(#sl-arrow-caution)"
          />
          <text
            x="248"
            y="62"
            fontSize="8.5"
            fill={s.caution.fg}
            fontFamily={theme.typography.fontSans}
          >
            bigger baskets
          </text>

          {/* Driver -> Outcome */}
          <line
            x1="138"
            y1="100"
            x2="220"
            y2="100"
            stroke={s.adjusted.fg}
            strokeWidth="1.75"
            strokeDasharray="4 2"
            markerEnd="url(#sl-arrow-adjusted)"
          />
          <text
            x="180"
            y="94"
            textAnchor="middle"
            fontSize="8.5"
            fontWeight="600"
            fill={s.adjusted.fg}
            fontFamily={theme.typography.fontSans}
          >
            Adj. assoc. −$41.41
          </text>
          <text
            x="180"
            y="112"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            (Raw +$6.47)
          </text>
        </svg>
      );

    case 'before_after_vs_ab':
      return (
        <svg
          role="img"
          aria-label="Comparison between a sequential before/after timeline with outside confounders and a simultaneous randomized A/B split"
          viewBox="0 0 360 108"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          {/* Left: Before / After */}
          <text
            x="14"
            y="20"
            fontSize="10"
            fontWeight="700"
            fill={s.caution.fg}
            fontFamily={theme.typography.fontSans}
          >
            Before / After (Observational)
          </text>
          <rect
            x="14"
            y="32"
            width="66"
            height="28"
            rx="4"
            fill={s.raw.bg}
            stroke={s.raw.border}
          />
          <text
            x="47"
            y="49"
            textAnchor="middle"
            fontSize="9.5"
            fill={s.raw.fg}
            fontFamily={theme.typography.fontSans}
          >
            Oct (31d)
          </text>
          <text
            x="89"
            y="49"
            textAnchor="middle"
            fontSize="11"
            fill={c.textMuted}
          >
            →
          </text>
          <rect
            x="98"
            y="32"
            width="66"
            height="28"
            rx="4"
            fill={s.caution.bg}
            stroke={s.caution.fg}
          />
          <text
            x="131"
            y="49"
            textAnchor="middle"
            fontSize="9.5"
            fill={s.caution.fg}
            fontFamily={theme.typography.fontSans}
          >
            Nov (30d)
          </text>
          <text
            x="14"
            y="78"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            Calendar, ad mix &amp; events
          </text>
          <text
            x="14"
            y="90"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            change at the same time.
          </text>

          {/* Divider */}
          <line
            x1="180"
            y1="12"
            x2="180"
            y2="96"
            stroke={c.borderStrong}
            strokeWidth="1"
          />

          {/* Right: Randomized A/B */}
          <text
            x="194"
            y="20"
            fontSize="10"
            fontWeight="700"
            fill={s.up.fg}
            fontFamily={theme.typography.fontSans}
          >
            Randomized A/B Split
          </text>
          <rect
            x="194"
            y="29"
            width="150"
            height="17"
            rx="4"
            fill={s.raw.bg}
            stroke={s.raw.border}
          />
          <text
            x="269"
            y="41"
            textAnchor="middle"
            fontSize="9"
            fill={s.raw.fg}
            fontFamily={theme.typography.fontSans}
          >
            Control A (50% · same days)
          </text>
          <rect
            x="194"
            y="50"
            width="150"
            height="17"
            rx="4"
            fill={s.up.bg}
            stroke={s.up.fg}
          />
          <text
            x="269"
            y="62"
            textAnchor="middle"
            fontSize="9"
            fontWeight="600"
            fill={s.up.fg}
            fontFamily={theme.typography.fontSans}
          >
            Variant B (50% · same days)
          </text>
          <text
            x="194"
            y="84"
            fontSize="8.5"
            fill={c.textSecondary}
            fontFamily={theme.typography.fontSans}
          >
            Outside forces hit A &amp; B equally.
          </text>
        </svg>
      );

    case 'rate_vs_mix':
      return (
        <svg
          role="img"
          aria-label="Rate vs mix waterfall: Rate +0.59 pp, Mix -0.98 pp, Total -0.39 pp"
          viewBox="0 0 360 110"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          {/* Baseline zero line */}
          <line
            x1="28"
            y1="58"
            x2="334"
            y2="58"
            stroke={c.borderStrong}
            strokeWidth="1.25"
          />
          <text
            x="22"
            y="61"
            textAnchor="end"
            fontSize="8.5"
            fill={c.textMuted}
            fontFamily={theme.typography.fontMono}
          >
            0
          </text>

          {/* Rate bar (+0.59 pp) */}
          <rect
            x="52"
            y="30"
            width="64"
            height="28"
            rx="3"
            fill={s.up.solidBg}
          />
          <text
            x="84"
            y="24"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="700"
            fill={s.up.fg}
            fontFamily={theme.typography.fontMono}
          >
            +0.59 pp
          </text>
          <text
            x="84"
            y="96"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="600"
            fill={c.textPrimary}
            fontFamily={theme.typography.fontSans}
          >
            Rate effect
          </text>
          <text
            x="84"
            y="106"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            6/6 channels up
          </text>

          {/* Connector */}
          <line
            x1="116"
            y1="30"
            x2="152"
            y2="30"
            stroke={c.textMuted}
            strokeWidth="1"
            strokeDasharray="2 2"
          />

          {/* Mix bar (-0.98 pp, starts at +0.59 -> ends at -0.39) */}
          <rect
            x="152"
            y="30"
            width="64"
            height="47"
            rx="3"
            fill={s.down.solidBg}
          />
          <text
            x="184"
            y="24"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="700"
            fill={s.down.fg}
            fontFamily={theme.typography.fontMono}
          >
            −0.98 pp
          </text>
          <text
            x="184"
            y="96"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="600"
            fill={c.textPrimary}
            fontFamily={theme.typography.fontSans}
          >
            Mix effect
          </text>
          <text
            x="184"
            y="106"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            Paid Social surge
          </text>

          {/* Connector */}
          <line
            x1="216"
            y1="77"
            x2="252"
            y2="77"
            stroke={c.textMuted}
            strokeWidth="1"
            strokeDasharray="2 2"
          />

          {/* Total bar (-0.39 pp) */}
          <rect
            x="252"
            y="58"
            width="64"
            height="19"
            rx="3"
            fill={s.raw.solidBg}
          />
          <text
            x="284"
            y="52"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="700"
            fill={s.raw.fg}
            fontFamily={theme.typography.fontMono}
          >
            −0.39 pp
          </text>
          <text
            x="284"
            y="96"
            textAnchor="middle"
            fontSize="9.5"
            fontWeight="600"
            fill={c.textPrimary}
            fontFamily={theme.typography.fontSans}
          >
            Total change
          </text>
          <text
            x="284"
            y="106"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            13.06% → 12.67%
          </text>
        </svg>
      );

    case 'changepoint':
      return (
        <svg
          role="img"
          aria-label="Time series step-change diagram showing mobile checkout latency jumping +170 ms on August 12"
          viewBox="0 0 360 106"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          {/* Baseline noisy series before Aug 12 */}
          <polyline
            fill="none"
            stroke={s.raw.fg}
            strokeWidth="1.5"
            points="22,74 42,68 62,76 82,70 102,75 122,67 142,73 162,69 182,74 198,71"
          />
          {/* Pre-break mean line */}
          <line
            x1="22"
            y1="72"
            x2="198"
            y2="72"
            stroke={s.adjusted.fg}
            strokeWidth="2"
          />

          {/* Step up on Aug 12 */}
          <line
            x1="202"
            y1="14"
            x2="202"
            y2="92"
            stroke={s.down.fg}
            strokeWidth="1.75"
            strokeDasharray="4 3"
          />

          {/* Post-break noisy series */}
          <polyline
            fill="none"
            stroke={s.raw.fg}
            strokeWidth="1.5"
            points="204,35 224,30 244,37 264,31 284,36 304,29 324,35 342,32"
          />
          {/* Post-break mean line */}
          <line
            x1="204"
            y1="33"
            x2="342"
            y2="33"
            stroke={s.down.fg}
            strokeWidth="2"
          />

          {/* Labels */}
          <text
            x="105"
            y="88"
            textAnchor="middle"
            fontSize="9"
            fill={s.adjusted.fg}
            fontFamily={theme.typography.fontSans}
          >
            Prior plateau (~819 ms)
          </text>
          <text
            x="275"
            y="22"
            textAnchor="middle"
            fontSize="9"
            fontWeight="700"
            fill={s.down.fg}
            fontFamily={theme.typography.fontSans}
          >
            New plateau (+170 ms)
          </text>
          <rect
            x="160"
            y="45"
            width="84"
            height="17"
            rx="3"
            fill={s.down.bg}
            stroke={s.down.fg}
          />
          <text
            x="202"
            y="57"
            textAnchor="middle"
            fontSize="8.5"
            fontWeight="700"
            fill={s.down.fg}
            fontFamily={theme.typography.fontMono}
          >
            Aug 12 break
          </text>
        </svg>
      );

    case 'mean_vs_median':
    default:
      return (
        <svg
          role="img"
          aria-label="Right-skewed order value curve showing median at $92 and mean pulled right to $132 by 6 wholesale orders"
          viewBox="0 0 360 108"
          className="h-auto w-full rounded-md border"
          style={{
            backgroundColor: c.surfaceSubtle,
            borderColor: c.border,
          }}
        >
          {/* X axis */}
          <line
            x1="20"
            y1="82"
            x2="340"
            y2="82"
            stroke={c.borderStrong}
            strokeWidth="1.25"
          />

          {/* Skewed density curve */}
          <path
            d="M 24 82 C 44 80, 56 22, 86 24 C 118 26, 134 62, 180 76 C 216 81, 260 82, 336 82 Z"
            fill={s.adjusted.bg}
            stroke={s.adjusted.fg}
            strokeWidth="1.75"
          />

          {/* Median line */}
          <line
            x1="92"
            y1="16"
            x2="92"
            y2="82"
            stroke={s.up.fg}
            strokeWidth="2"
          />
          <text
            x="92"
            y="12"
            textAnchor="middle"
            fontSize="9"
            fontWeight="700"
            fill={s.up.fg}
            fontFamily={theme.typography.fontSans}
          >
            Median $92
          </text>

          {/* Mean line */}
          <line
            x1="154"
            y1="28"
            x2="154"
            y2="82"
            stroke={s.down.fg}
            strokeWidth="2"
            strokeDasharray="4 2"
          />
          <text
            x="166"
            y="36"
            textAnchor="start"
            fontSize="9"
            fontWeight="700"
            fill={s.down.fg}
            fontFamily={theme.typography.fontSans}
          >
            Mean $132 (pulled right)
          </text>

          {/* Wholesale whale dots */}
          <circle cx="294" cy="79" r="3.5" fill={s.down.fg} />
          <circle cx="308" cy="79" r="3.5" fill={s.down.fg} />
          <circle cx="322" cy="79" r="3.5" fill={s.down.fg} />
          <text
            x="306"
            y="66"
            textAnchor="middle"
            fontSize="8.5"
            fontWeight="600"
            fill={s.down.fg}
            fontFamily={theme.typography.fontSans}
          >
            6 wholesale orders
          </text>
          <text
            x="306"
            y="96"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            up to $12.6k
          </text>
          <text
            x="88"
            y="96"
            textAnchor="middle"
            fontSize="8"
            fill={c.textMuted}
            fontFamily={theme.typography.fontSans}
          >
            typical retail orders
          </text>
        </svg>
      );
  }
}
