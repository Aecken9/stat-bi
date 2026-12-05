import { useEffect, useRef, useState } from 'react';
import { ApiError, post } from '../api/client';
import { asSentence, describeError } from '../api/errors';
import type { Coverage, Notice } from './coverage';

export interface PanelState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  notice: Notice | null;
}

export interface PanelRequest {
  /** False while the view does not apply (an uploaded dataset has no dashboard). */
  enabled: boolean;
  path: string;
  /** The request body as JSON: a new string means a new request. */
  body: string;
  coverage?: Coverage;
  /** Keep the previous answer on screen while the next one loads. */
  keepStale?: boolean;
  /** Bump to send the same request again. */
  attempt: number;
}

const WAITING = { data: null, loading: true, error: null, notice: null };

/** One dashboard request, with its loading, error and nothing-to-show states. */
export function usePanel<T>({
  enabled,
  path,
  body,
  coverage = 'ok',
  keepStale = true,
  attempt,
}: PanelRequest): PanelState<T> {
  const [state, setState] = useState<PanelState<T>>(WAITING);
  const send = enabled && coverage === 'ok';
  const keepRef = useRef(keepStale);
  keepRef.current = keepStale;

  useEffect(() => {
    if (!send) {
      // A blocked or inapplicable view must not come back showing an old answer.
      setState(WAITING);
      return;
    }
    const controller = new AbortController();
    setState((prev) => ({
      data: keepRef.current ? prev.data : null,
      loading: true,
      error: null,
      notice: null,
    }));
    post<T, unknown>(path, JSON.parse(body), { signal: controller.signal })
      .then((data) => {
        // A response that lands after its request was superseded must not overwrite the new one.
        if (controller.signal.aborted) return;
        setState({ data, loading: false, error: null, notice: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const tooLittle = err instanceof ApiError && err.code === 'insufficient_data';
        setState({
          data: null,
          loading: false,
          error: tooLittle ? null : describeError(err),
          notice: tooLittle
            ? { title: 'Not enough data for this view', detail: asSentence(err.message) }
            : null,
        });
      });
    return () => controller.abort();
  }, [send, path, body, attempt]);

  // Answered from the date range alone, so it shows in the same render.
  if (enabled && typeof coverage === 'object') {
    return { data: null, loading: false, error: null, notice: coverage };
  }
  return send ? state : WAITING;
}
