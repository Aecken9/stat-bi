import { create } from 'zustand';
import { isUsingMocks, post } from '../api/client';
import { describeError } from '../api/errors';
import type { components } from '../api/types';

export type SessionTestRecord = components['schemas']['SessionTestRecord'];
export type SessionBudgetRequest = components['schemas']['SessionBudgetRequest'];
export type SessionBudgetResponse = components['schemas']['SessionBudgetResponse'];
export type SessionBudgetEntry = components['schemas']['SessionBudgetEntry'];
export type ExploreResponse = components['schemas']['ExploreResponse'];

export interface SessionResetLogEntry {
  resetAt: string;
  clearedTests: number;
}

const STORAGE_KEY = 'statlens.sessionBudget.v1';
const RESET_LOG_KEY = 'statlens.sessionBudgetResets.v1';

function readStorage<T>(key: string, fallback: T): T {
  if (typeof window === 'undefined') return fallback;
  try {
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeStorage(key: string, value: unknown): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota / private-mode write errors; keep in-memory state working.
  }
}

function normalizeSql(sql: string): string {
  return sql.trim().replace(/\s+/g, ' ');
}

/**
 * Identity of a test for re-run de-duplication: `(source, normalized_sql, params, label, metric)`.
 * Distinct tests can share one SQL trace (four KPI cards, several Explore findings read from the
 * same query), so the label and metric keep them apart; only a true re-run collapses. Mirrors
 * `backend/app/services/insights_budget.py::_dedupe_key`.
 */
function dedupeKey(rec: SessionTestRecord): string {
  const identity = `${rec.label}::${rec.metric}`;
  if (!rec.sql || rec.sql.length === 0) {
    return `${rec.source}::__no_sql__::${identity}`;
  }
  const sig = rec.sql
    .map((entry) => `${normalizeSql(entry.sql)}::${JSON.stringify(entry.params)}`)
    .join('|');
  return `${rec.source}::${sig}::${identity}`;
}

/** Small stable string hash so a scan id can include the exact query without storing it twice. */
function shortHash(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i += 1) {
    h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  }
  return (h >>> 0).toString(36);
}

function mergeRecords(
  existing: SessionTestRecord[],
  incoming: SessionTestRecord[],
): SessionTestRecord[] {
  const indexByKey = new Map<string, number>();
  const out = [...existing];
  out.forEach((rec, i) => indexByKey.set(dedupeKey(rec), i));

  for (const rec of incoming) {
    const key = dedupeKey(rec);
    const prevIdx = indexByKey.get(key);
    if (prevIdx !== undefined) {
      const prev = out[prevIdx];
      out[prevIdx] = {
        ...prev,
        ran_at: rec.ran_at,
        p_value: rec.p_value ?? prev.p_value,
        verdict_state: rec.verdict_state ?? prev.verdict_state,
        family_size: rec.family_size ?? prev.family_size,
        scan_id: rec.scan_id ?? prev.scan_id,
        scan_p_values: rec.scan_p_values ?? prev.scan_p_values,
      };
    } else {
      indexByKey.set(key, out.length);
      out.push(rec);
    }
  }
  return out;
}

let activeSyncController: AbortController | null = null;

export interface SessionBudgetStoreState {
  alpha: number;
  tests: SessionTestRecord[];
  budget: SessionBudgetResponse | null;
  loading: boolean;
  error: string | null;
  drawerOpen: boolean;
  resetLog: SessionResetLogEntry[];

  setDrawerOpen: (open: boolean) => void;
  setAlpha: (alpha: number) => void;
  recordTests: (incoming: SessionTestRecord[]) => void;
  recordExploreScan: (scanId: string, response: ExploreResponse) => void;
  syncBudget: () => Promise<void>;
  resetSession: () => void;
}

const initialTests = readStorage<SessionTestRecord[]>(STORAGE_KEY, []);
const initialResets = readStorage<SessionResetLogEntry[]>(RESET_LOG_KEY, []);

export const useSessionBudgetStore = create<SessionBudgetStoreState>((set, get) => ({
  alpha: 0.05,
  tests: initialTests,
  budget: null,
  loading: false,
  error: null,
  drawerOpen: false,
  resetLog: initialResets,

  setDrawerOpen: (drawerOpen) => {
    set({ drawerOpen });
    if (drawerOpen) {
      void get().syncBudget();
    }
  },

  setAlpha: (alpha) => {
    set({ alpha });
    void get().syncBudget();
  },

  recordTests: (incoming) => {
    if (incoming.length === 0) return;
    const merged = mergeRecords(get().tests, incoming);
    writeStorage(STORAGE_KEY, merged);
    set({ tests: merged });
    void get().syncBudget();
  },

  recordExploreScan: (scanId, response) => {
    if (response.n_tests <= 0 || response.findings.length === 0) return;
    const now = new Date().toISOString();
    const scanPValues = response.findings
      .map((f) => f.p_value)
      .filter((p): p is number => typeof p === 'number' && Number.isFinite(p));
    // Record up to top 5 findings from the scan, all sharing `scan_id` and `family_size`
    // so the session budget counts all `response.n_tests` hypotheses without double-counting.
    const records: SessionTestRecord[] = response.findings.slice(0, 5).map((f) => ({
      id: `${scanId}-${f.id}`,
      ran_at: now,
      source: 'explore',
      label: f.title,
      metric: f.metric,
      p_value: f.p_value,
      verdict_state: f.verdict.state,
      sql: f.sql,
      family_size: response.n_tests,
      scan_id: scanId,
      scan_p_values: scanPValues.length > 0 ? scanPValues : null,
    }));
    get().recordTests(records);
  },

  syncBudget: async () => {
    const { tests, alpha } = get();
    if (tests.length === 0 && !isUsingMocks()) {
      set({
        budget: {
          n_tests: 0,
          n_with_p: 0,
          alpha,
          fdr_method: 'bh',
          n_raw_significant: 0,
          n_fdr_significant: 0,
          badge_text: '0 tests this session · FDR-adjusted',
          warning: null,
          entries: [],
          sql: [],
        },
        loading: false,
        error: null,
      });
      return;
    }

    activeSyncController?.abort();
    const controller = new AbortController();
    activeSyncController = controller;
    set({ loading: true, error: null });

    try {
      const res = await post<SessionBudgetResponse, SessionBudgetRequest>(
        '/api/insights/session-budget',
        { alpha, tests },
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      set({ budget: res, loading: false, error: null });
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') return;
      set({ loading: false, error: describeError(err) });
    }
  },

  resetSession: () => {
    activeSyncController?.abort();
    const current = get();
    const cleared = current.budget?.n_tests ?? current.tests.length;
    const entry: SessionResetLogEntry = {
      resetAt: new Date().toISOString(),
      clearedTests: cleared,
    };
    const nextResets = [entry, ...current.resetLog].slice(0, 20);
    writeStorage(STORAGE_KEY, []);
    writeStorage(RESET_LOG_KEY, nextResets);
    set({
      tests: [],
      resetLog: nextResets,
      budget: {
        n_tests: 0,
        n_with_p: 0,
        alpha: current.alpha,
        fdr_method: 'bh',
        n_raw_significant: 0,
        n_fdr_significant: 0,
        badge_text: '0 tests this session · FDR-adjusted',
        warning: null,
        entries: [],
        sql: [],
      },
      loading: false,
      error: null,
    });
  },
}));

type StatLabSource = 'hypothesis' | 'regression' | 'timeseries' | 'distribution' | 'event_impact';
type VerdictState = components['schemas']['Verdict']['state'];
type SqlTraceEntry = components['schemas']['SqlTraceEntry'];

const STATLAB_ROUTE_MAP: readonly { suffix: string; source: StatLabSource }[] = [
  { suffix: '/api/statlab/hypothesis', source: 'hypothesis' },
  { suffix: '/api/statlab/regression', source: 'regression' },
  { suffix: '/api/statlab/timeseries', source: 'timeseries' },
  { suffix: '/api/statlab/distribution', source: 'distribution' },
  { suffix: '/api/statlab/event-impact', source: 'event_impact' },
];

function isFiniteProb(val: unknown): val is number {
  return typeof val === 'number' && Number.isFinite(val) && val >= 0 && val <= 1;
}

function asSqlTrace(val: unknown): SqlTraceEntry[] {
  if (!Array.isArray(val)) return [];
  return val.filter(
    (entry): entry is SqlTraceEntry =>
      Boolean(entry) &&
      typeof entry === 'object' &&
      typeof (entry as { label?: unknown }).label === 'string' &&
      typeof (entry as { sql?: unknown }).sql === 'string',
  );
}

function asVerdictState(val: unknown): VerdictState | null {
  if (
    val === 'clear_change' ||
    val === 'no_meaningful_change' ||
    val === 'inconclusive' ||
    val === 'insufficient_data'
  ) {
    return val;
  }
  return null;
}

function extractStatLabRecords(
  source: StatLabSource,
  reqBody: Record<string, unknown> | null,
  payload: Record<string, unknown>,
): SessionTestRecord[] {
  const now = new Date().toISOString();
  const sql = asSqlTrace(payload.sql);
  const interp = (
    payload.interpretation as { executive?: { headline?: string } } | undefined
  )?.executive;
  const verdict = payload.verdict as { p_value?: unknown; state?: unknown } | undefined;
  const metricFromReq =
    typeof reqBody?.metric === 'string'
      ? reqBody.metric
      : typeof reqBody?.outcome === 'string'
        ? reqBody.outcome
        : source;

  if (source === 'hypothesis') {
    const result = payload.result as
      | { p_value?: unknown; groups?: Array<{ name?: string; p_value?: unknown }> }
      | undefined;
    const groupBy = typeof reqBody?.group_by === 'string' ? reqBody.group_by : 'all';
    const groupPValues = Array.isArray(result?.groups)
      ? result.groups.map((g) => g.p_value).filter((p): p is number => isFiniteProb(p))
      : [];
    // A multi-group family (each group tested against the pooled rate) is one scan of m tests.
    if (groupPValues.length > 1) {
      const minP = Math.min(...groupPValues);
      return [
        {
          id: `hyp-multi-${metricFromReq}-${groupBy}-${Date.now()}`,
          ran_at: now,
          source: 'hypothesis',
          label: interp?.headline ?? `Hypothesis family test (${metricFromReq} by ${groupBy})`,
          metric: metricFromReq,
          p_value: minP,
          verdict_state: asVerdictState(verdict?.state),
          sql,
          family_size: groupPValues.length,
          scan_id: `hyp-${metricFromReq}-${groupBy}-${shortHash(JSON.stringify(sql))}`,
          scan_p_values: groupPValues,
        },
      ];
    }
    const p = isFiniteProb(verdict?.p_value)
      ? verdict.p_value
      : isFiniteProb(result?.p_value)
        ? result.p_value
        : groupPValues.length === 1
          ? groupPValues[0]
          : null;
    return [
      {
        id: `hyp-${metricFromReq}-${Date.now()}`,
        ran_at: now,
        source: 'hypothesis',
        label: interp?.headline ?? `Hypothesis test (${metricFromReq})`,
        metric: metricFromReq,
        p_value: p,
        verdict_state: asVerdictState(verdict?.state),
        sql,
      },
    ];
  }

  if (source === 'regression') {
    // The tested hypothesis is the treatment term's adjusted coefficient (not the intercept).
    const coefs = Array.isArray(payload.adjusted)
      ? (payload.adjusted as Array<{ term?: string; p_value?: unknown }>)
      : [];
    const treatment = typeof payload.treatment === 'string' ? payload.treatment : null;
    const row = treatment !== null ? coefs.find((c) => c.term === treatment) : undefined;
    const primaryP = isFiniteProb(verdict?.p_value)
      ? verdict.p_value
      : isFiniteProb(row?.p_value)
        ? row.p_value
        : null;
    return [
      {
        id: `reg-${metricFromReq}-${Date.now()}`,
        ran_at: now,
        source: 'regression',
        label: interp?.headline ?? `Driver regression (${metricFromReq}, ${treatment ?? 'driver'})`,
        metric: metricFromReq,
        p_value: primaryP,
        verdict_state: asVerdictState(verdict?.state),
        sql,
      },
    ];
  }

  if (source === 'timeseries') {
    const cusumP = (payload.cusum_p as { value?: unknown } | undefined)?.value;
    const cps = Array.isArray(payload.changepoints)
      ? (payload.changepoints as Array<{ p_value?: unknown }>)
      : [];
    const p = isFiniteProb(cusumP)
      ? cusumP
      : isFiniteProb(cps[0]?.p_value)
        ? cps[0].p_value
        : null;
    return [
      {
        id: `ts-${metricFromReq}-${Date.now()}`,
        ran_at: now,
        source: 'timeseries',
        label: interp?.headline ?? `Time-series changepoint (${metricFromReq})`,
        metric: metricFromReq,
        p_value: p,
        verdict_state: cps.length > 0 ? 'clear_change' : 'inconclusive',
        sql,
      },
    ];
  }

  if (source === 'event_impact') {
    const p = isFiniteProb(verdict?.p_value) ? verdict.p_value : null;
    return [
      {
        id: `did-${metricFromReq}-${Date.now()}`,
        ran_at: now,
        source: 'event_impact',
        label: interp?.headline ?? `Event impact DiD (${metricFromReq})`,
        metric: metricFromReq,
        p_value: p,
        verdict_state: asVerdictState(verdict?.state),
        sql,
      },
    ];
  }

  // distribution: descriptive diagnostic (no p-value, still logged in SQL audit trail)
  return [
    {
      id: `dist-${metricFromReq}-${Date.now()}`,
      ran_at: now,
      source: 'distribution',
      label: interp?.headline ?? `Distribution diagnostic (${metricFromReq})`,
      metric: metricFromReq,
      p_value: null,
      verdict_state: null,
      sql,
    },
  ];
}

/**
 * Passively records every live Stat Lab POST response into the session multiplicity budget
 * without modifying StatLab modules or the shared API client. Returns a cleanup callback.
 */
export function installStatLabSessionRecorder(): () => void {
  if (typeof window === 'undefined' || typeof window.fetch !== 'function') {
    return () => undefined;
  }

  const originalFetch = window.fetch.bind(window);

  const wrappedFetch: typeof window.fetch = async (input, init) => {
    const response = await originalFetch(input, init);
    try {
      const urlStr =
        typeof input === 'string'
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const cleanPath = urlStr.split('?')[0].split('#')[0];
      const match = STATLAB_ROUTE_MAP.find((r) => cleanPath.endsWith(r.suffix));
      if (match && response.ok) {
        let reqBody: Record<string, unknown> | null = null;
        if (typeof init?.body === 'string') {
          try {
            const parsed = JSON.parse(init.body) as unknown;
            if (parsed && typeof parsed === 'object') {
              reqBody = parsed as Record<string, unknown>;
            }
          } catch {
            reqBody = null;
          }
        }
        void response
          .clone()
          .json()
          .then((payload: unknown) => {
            if (!payload || typeof payload !== 'object') return;
            const records = extractStatLabRecords(
              match.source,
              reqBody,
              payload as Record<string, unknown>,
            );
            if (records.length > 0) {
              useSessionBudgetStore.getState().recordTests(records);
            }
          })
          .catch(() => undefined);
      }
    } catch {
      // Never interfere with the underlying fetch call.
    }
    return response;
  };

  window.fetch = wrappedFetch;
  return () => {
    if (window.fetch === wrappedFetch) {
      window.fetch = originalFetch;
    }
  };
}
