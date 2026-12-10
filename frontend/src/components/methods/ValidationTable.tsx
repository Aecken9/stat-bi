import type { ValidationCheck } from '../../methods/results';
import { EstimateStrip } from './EstimateStrip';
import { METRIC_LABELS, bandText, pct, rowStatus } from './format';
import { ResultPill } from './ResultPill';

export interface ValidationTableProps {
  caption: string;
  checks: ValidationCheck[];
}

/** One module's checks: estimate ± simulation error against the target band, with a status pill. */
export function ValidationTable({ caption, checks }: ValidationTableProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[760px] border-collapse text-left text-[13px]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-border text-ink-muted">
            <th scope="col" className="py-2 pr-3 font-medium">
              Method and scenario
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              What is counted
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Estimate ± error
            </th>
            <th scope="col" className="px-3 py-2 font-medium">
              Against target
            </th>
            <th scope="col" className="px-3 py-2 text-right font-medium">
              Runs
            </th>
            <th scope="col" className="py-2 pl-3 font-medium">
              Result
            </th>
          </tr>
        </thead>
        <tbody>
          {checks.map((check) => (
            <tr
              key={check.id}
              id={`check-${check.id}`}
              data-check-id={check.id}
              className="scroll-mt-4 border-b border-border/70 align-top last:border-b-0"
            >
              <th scope="row" className="py-2.5 pr-3 font-normal">
                <div className="font-medium text-ink">{check.method}</div>
                <div className="text-ink-secondary">{check.scenario}</div>
                {check.note && <div className="mt-1 text-ink-muted">{check.note}</div>}
              </th>
              <td className="px-3 py-2.5 text-ink-secondary">{METRIC_LABELS[check.metric]}</td>
              <td className="tabular-nums whitespace-nowrap px-3 py-2.5 text-right text-ink">
                <span className="font-medium">{pct(check.estimate)}</span>
                <span className="text-ink-muted"> ± {pct(check.mc_se)}</span>
              </td>
              <td className="px-3 py-2.5">
                <div className="flex flex-col gap-1">
                  <EstimateStrip check={check} />
                  <span className="tabular-nums text-ink-secondary">
                    {check.role === 'contrast' ? 'expected: ' : 'target: '}
                    {bandText(check)}
                  </span>
                </div>
              </td>
              <td className="tabular-nums px-3 py-2.5 text-right text-ink-secondary">
                {check.n_reps.toLocaleString('en-US')}
              </td>
              <td className="py-2.5 pl-3">
                <ResultPill status={rowStatus(check)} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
