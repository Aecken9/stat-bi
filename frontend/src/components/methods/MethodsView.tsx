import { useMemo } from 'react';
import { validationResults, type ValidationCheck, type ValidationResults } from '../../methods/results';
import { semanticColors } from '../../theme';
import { Term } from '../explain';
import {
  METRIC_HELP,
  METRIC_LABELS,
  MODULE_INTRO,
  MODULE_ORDER,
  formatRunDate,
  formatRuntime,
  pct,
} from './format';
import { PowerCurves } from './PowerCurves';
import { ValidationTable } from './ValidationTable';

export interface MethodsViewProps {
  /** Defaults to the committed full-run results. */
  results?: ValidationResults;
}

interface ModuleGroup {
  name: string;
  checks: ValidationCheck[];
  guarantees: number;
  passed: number;
  failed: ValidationCheck[];
}

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

function groupByModule(checks: ValidationCheck[]): ModuleGroup[] {
  const byName = new Map<string, ValidationCheck[]>();
  for (const check of checks) byName.set(check.module, [...(byName.get(check.module) ?? []), check]);
  const rank = (name: string) => {
    const i = MODULE_ORDER.indexOf(name);
    return i === -1 ? MODULE_ORDER.length : i;
  };
  return [...byName.entries()]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([name, group]) => {
      const guarantees = group.filter((c) => c.role === 'guarantee');
      return {
        name,
        checks: group,
        guarantees: guarantees.length,
        passed: guarantees.filter((c) => c.pass).length,
        failed: guarantees.filter((c) => !c.pass),
      };
    });
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[13px] text-ink-muted">{label}</dt>
      <dd className="tabular-nums break-words text-[13px] font-medium text-ink">{value}</dd>
    </div>
  );
}

/** The Methods validation page: how often each method is wrong, measured by simulation. */
export function MethodsView({ results = validationResults }: MethodsViewProps) {
  const groups = useMemo(() => groupByModule(results.checks), [results.checks]);
  const failing = groups.flatMap((g) => g.failed);
  const { summary } = results;
  const reps = results.replicates;
  const mode = results.mode === 'full' ? 'Full run' : 'Quick run (CI)';

  return (
    <div data-testid="methods-view" className="mx-auto w-full max-w-[1440px] space-y-6">
      <header className="rounded-lg border border-border bg-surface p-card shadow-card">
        <h2 className="text-lg font-semibold text-ink">Methods validation</h2>
        <p className="mt-2 max-w-[78ch] text-[13px] leading-relaxed text-ink-secondary">
          How often is each method wrong? To find out, we simulate datasets where we know the
          answer: no real difference, a difference of a known size, a planted paradox, a planted
          break. We run the same functions the app uses on each one, and count the misses. Repeat
          that thousands of times and the share of misses is the method&rsquo;s{' '}
          <Term id="alpha">false-positive rate</Term>, the share of{' '}
          <Term id="confidence_interval">confidence intervals</Term> that contain the truth, or its{' '}
          <Term id="power">power</Term>. Every simulation uses a fixed seed, so you can reproduce
          any number on this page.
        </p>
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 border-t border-border pt-4 sm:grid-cols-3 lg:grid-cols-6">
          <Fact label="Generated" value={formatRunDate(results.run_date)} />
          <Fact label="Run type" value={mode} />
          <Fact label="Code version" value={results.git_sha.slice(0, 10)} />
          <Fact
            label="Runs per check"
            value={`${(reps.cheap ?? 0).toLocaleString('en-US')} (${(reps.slow ?? 0).toLocaleString('en-US')} for slow ones)`}
          />
          <Fact label="Random seed" value={String(results.base_seed)} />
          <Fact label="Took" value={formatRuntime(results.runtime_seconds)} />
        </dl>
      </header>

      <section aria-labelledby="methods-summary" className="space-y-3">
        <h3 id="methods-summary" className="text-sm font-semibold text-ink">
          At a glance
        </h3>
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-ink-secondary">
          <span
            data-testid="methods-summary-count"
            className="tabular-nums rounded-full border px-3 py-1 font-medium"
            style={
              failing.length === 0
                ? {
                    backgroundColor: semanticColors.adjusted.bg,
                    color: semanticColors.adjusted.fg,
                    borderColor: semanticColors.adjusted.border,
                  }
                : {
                    backgroundColor: semanticColors.caution.bg,
                    color: semanticColors.caution.fg,
                    borderColor: semanticColors.caution.border,
                  }
            }
          >
            {summary.guarantees_passed} of {summary.guarantees} checks within target
          </span>
          <span>
            plus {summary.contrasts} deliberately naive contrasts that show what each safeguard
            buys ({summary.contrasts_passed} showed the problem).
          </span>
        </div>
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {groups.map((group) => (
            <li key={group.name}>
              <a
                href={`#methods-${slug(group.name)}`}
                className="block rounded-md border border-border bg-surface px-3 py-2 text-[13px] hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <span className="block font-medium text-ink">{group.name}</span>
                <span className="tabular-nums text-ink-secondary">
                  {group.passed} of {group.guarantees} within target
                  {group.failed.length > 0 && (
                    <strong className="font-semibold" style={{ color: semanticColors.down.fg }}>
                      {' '}
                      · {group.failed.length} outside
                    </strong>
                  )}
                </span>
              </a>
            </li>
          ))}
        </ul>
        {failing.length > 0 && (
          <div
            role="note"
            className="max-w-[78ch] rounded-md border px-3 py-2 text-[13px]"
            style={{
              backgroundColor: semanticColors.caution.bg,
              borderColor: semanticColors.caution.border,
              color: semanticColors.caution.fg,
            }}
          >
            <strong className="font-semibold">Where a method misses its target, we say so.</strong>{' '}
            {failing.length === 1
              ? 'One check is outside its band'
              : `${failing.length} checks are outside their bands`}
. They are shown as they came out, and are marked in the tables below.
            <ul className="mt-1 list-disc pl-5">
              {failing.map((c) => (
                <li key={c.id}>
                  <a
                    href={`#check-${c.id}`}
                    className="underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    {c.module}: {METRIC_LABELS[c.metric].toLowerCase()} {pct(c.estimate)}
                  </a>{' '}
                  ({c.scenario})
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section aria-labelledby="methods-how" className="space-y-3">
        <h3 id="methods-how" className="text-sm font-semibold text-ink">
          How to read a row
        </h3>
        <dl className="grid grid-cols-1 gap-3 text-[13px] md:grid-cols-2 xl:grid-cols-5">
          {(Object.keys(METRIC_LABELS) as (keyof typeof METRIC_LABELS)[]).map((metric) => (
            <div key={metric} className="rounded-md border border-border bg-surface px-3 py-2">
              <dt className="font-medium text-ink">{METRIC_LABELS[metric]}</dt>
              <dd className="mt-0.5 text-ink-secondary">{METRIC_HELP[metric]}</dd>
            </div>
          ))}
        </dl>
        <p className="max-w-[78ch] text-[13px] leading-relaxed text-ink-secondary">
          Each estimate is a share of simulated runs, so it carries its own simulation error (the
          &ldquo;±&rdquo; value, the binomial standard error). A row passes when the estimate sits
          inside the target band after allowing {results.tolerance_z} standard errors of that
          noise. The little strip shows the estimate (dot) against the shaded target, with a whisker of that
          allowance: a row is within target when its whisker reaches the shading. The axis range
          is printed at each end and differs between rows.
          Rows marked <em>contrast</em> run a deliberately naive version, for example one that
          ignores repeat customers, and are expected to miss.
        </p>
      </section>

      <section aria-labelledby="methods-power" className="space-y-3">
        <h3 id="methods-power" className="text-sm font-semibold text-ink">
          Power curves
        </h3>
        <p className="max-w-[78ch] text-[13px] leading-relaxed text-ink-secondary">
          <Term id="power">Power</Term> is how often a real effect is found. It climbs with the
          size of the effect; the dashed line is what theory predicts for the same data, and the
          bars are the simulation error.
        </p>
        <PowerCurves checks={results.checks} />
      </section>

      {groups.map((group) => (
        <section
          key={group.name}
          id={`methods-${slug(group.name)}`}
          data-testid={`methods-module-${slug(group.name)}`}
          aria-labelledby={`methods-h-${slug(group.name)}`}
          className="scroll-mt-4 space-y-3 rounded-lg border border-border bg-surface p-card shadow-card"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 id={`methods-h-${slug(group.name)}`} className="text-sm font-semibold text-ink">
              {group.name}
            </h3>
            <span className="tabular-nums text-[13px] text-ink-secondary">
              {group.passed} of {group.guarantees} within target
              {group.checks.length > group.guarantees &&
                ` · ${group.checks.length - group.guarantees} contrast${group.checks.length - group.guarantees === 1 ? '' : 's'}`}
            </span>
          </div>
          {MODULE_INTRO[group.name] && (
            <p className="max-w-[78ch] text-[13px] leading-relaxed text-ink-secondary">
              {MODULE_INTRO[group.name]}
            </p>
          )}
          <ValidationTable caption={`${group.name}: simulation results`} checks={group.checks} />
        </section>
      ))}

      <footer className="max-w-[78ch] pb-6 text-[13px] leading-relaxed text-ink-muted">
        Replicate <em>r</em> of a check draws from the seed sequence [{results.base_seed},
        check id, <em>r</em>]. Targets: false-positive rate {pct(results.bands.fpr?.[0] ?? 0.04, 0)}
        –{pct(results.bands.fpr?.[1] ?? 0.06, 0)} at the 5% level; 95% interval coverage{' '}
        {pct(results.bands.coverage?.[0] ?? 0.93, 0)}–{pct(results.bands.coverage?.[1] ?? 0.97, 0)}.
        Regenerate everything with <code className="font-mono">python -m app.validation.run --full</code>{' '}
        from <code className="font-mono">backend/</code> (see docs/validation/README.md).
      </footer>
    </div>
  );
}
