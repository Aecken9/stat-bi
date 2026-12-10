import type { ValidationCheck } from '../../methods/results';
import { semanticColors } from '../../theme';
import { bandText, pct, rowStatus, stripWindow } from './format';

const WIDTH = 132;
const HEIGHT = 18;
const PAD = 5; // keeps a dot at either end of the axis whole

/**
 * The estimate (dot) against the target band (shaded). The whisker is the allowance of the pass
 * rule, `tolerance_z` simulation errors either side: a row passes when it reaches the band.
 */
export function EstimateStrip({ check }: { check: ValidationCheck }) {
  const [lo, hi] = stripWindow(check);
  const x = (v: number) =>
    PAD + ((Math.min(Math.max(v, lo), hi) - lo) / (hi - lo)) * (WIDTH - 2 * PAD);
  const bandLeft = x(check.target_lo);
  const bandRight = x(check.target_hi);
  const reach = check.tolerance_z * check.mc_se;
  const whisker = [x(check.estimate - reach), x(check.estimate + reach)];
  const status = rowStatus(check);
  const ink =
    status === 'fail'
      ? semanticColors.down.fg
      : status === 'borderline'
        ? semanticColors.caution.fg
        : semanticColors.adjusted.fg;
  const label = `Estimate ${pct(check.estimate)}, plus or minus ${pct(check.mc_se)} simulation error; target ${bandText(check)}; axis ${pct(lo, 0)} to ${pct(hi, 0)}`;
  return (
    <div className="tabular-nums flex items-center gap-1 text-[13px] text-ink-muted">
      <span aria-hidden="true" className="w-8 text-right">
        {pct(lo, 0)}
      </span>
      <svg
        role="img"
        aria-label={label}
        width={WIDTH}
        height={HEIGHT}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="shrink-0"
      >
        <title>{label}</title>
        <rect x={0} y={7} width={WIDTH} height={4} rx={2} fill={semanticColors.raw.bg} />
        <rect
          x={bandLeft}
          y={3}
          width={Math.max(bandRight - bandLeft, 2)}
          height={12}
          rx={2}
          fill={semanticColors.adjusted.bg}
          stroke={semanticColors.adjusted.border}
        />
        <line x1={whisker[0]} x2={whisker[1]} y1={9} y2={9} stroke={ink} strokeWidth={1.5} />
        {whisker.map((end, i) => (
          <line key={i} x1={end} x2={end} y1={4} y2={14} stroke={ink} strokeWidth={1.5} />
        ))}
        <circle cx={x(check.estimate)} cy={9} r={3.5} fill={ink} />
      </svg>
      <span aria-hidden="true">{pct(hi, 0)}</span>
    </div>
  );
}
