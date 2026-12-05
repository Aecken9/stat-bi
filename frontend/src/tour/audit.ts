import { useEffect, useState } from 'react';
import { post } from '../api/client';
import type { components } from '../api/types';

type Blindspot = components['schemas']['Blindspot'];
type BlindspotsRequest = components['schemas']['BlindspotsRequest'];
type BlindspotsResponse = components['schemas']['BlindspotsResponse'];
type StatLabPreset = components['schemas']['StatLabPreset'];

export type BlindspotKind = Blindspot['kind'];
export type TourAudit = readonly Blindspot[];
export type TourPresetKind = 'confounding' | 'changepoint';

export const TOUR_DATASET = 'novacart';

const AUDIT_TIMEOUT_MS = 10000;
const NO_AUDIT: TourAudit = [];

/** Used only when the audit cannot be loaded; mirrors the API's own presets. */
const FALLBACK_PRESETS: Record<TourPresetKind, StatLabPreset> = {
  confounding: {
    module: 'regression',
    params: {
      outcome: 'net_margin',
      predictors: ['promo'],
      controls: ['tenure_days', 'tier'],
      family: 'ols',
    },
    filters: { dataset: TOUR_DATASET },
  },
  changepoint: {
    module: 'timeseries',
    params: { metric: 'checkout_latency_ms', freq: 'D', horizon: 30 },
    filters: { dataset: TOUR_DATASET, devices: ['mobile'] },
  },
};

let pending: Promise<TourAudit> | null = null;

/** Blindspot audit of the unfiltered NovaCart data, fetched once and shared by all steps. */
export function loadTourAudit(): Promise<TourAudit> {
  pending ??= post<BlindspotsResponse, BlindspotsRequest>(
    '/api/dashboard/blindspots',
    { filters: { dataset: TOUR_DATASET } },
    { signal: AbortSignal.timeout(AUDIT_TIMEOUT_MS) },
  )
    .then((response) => response.blindspots)
    .catch((err: unknown) => {
      pending = null;
      throw err;
    });
  return pending;
}

/** The Stat Lab preset an audit offers for a blindspot, else the built-in copy. */
export function presetFrom(audit: TourAudit, kind: TourPresetKind): StatLabPreset {
  return audit.find((item) => item.kind === kind)?.investigate ?? FALLBACK_PRESETS[kind];
}

/** `presetFrom` once the shared audit has settled. */
export async function loadPreset(kind: TourPresetKind): Promise<StatLabPreset> {
  try {
    return presetFrom(await loadTourAudit(), kind);
  } catch {
    return FALLBACK_PRESETS[kind];
  }
}

/** The audit behind the callout numbers; empty (no numbers) until it arrives. */
export function useTourAudit(active: boolean, visit: number): TourAudit {
  const [audit, setAudit] = useState<TourAudit>(NO_AUDIT);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    loadTourAudit()
      .then((items) => {
        if (!cancelled) setAudit(items);
      })
      .catch(() => {
        // Callouts keep their wording without numbers; the next step retries.
      });
    return () => {
      cancelled = true;
    };
  }, [active, visit]);

  return audit;
}
