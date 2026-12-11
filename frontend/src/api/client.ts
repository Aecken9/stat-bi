export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export interface RequestOptions {
  params?: Record<string, string | number | boolean | undefined>;
  signal?: AbortSignal;
  headers?: Record<string, string>;
  /** Called with the headers of a successful `get` response; never in mock mode. */
  onHeaders?: (headers: Headers) => void;
}

const mockModules = import.meta.glob<{ default: unknown }>('../mocks/*.json');

/**
 * Convert an API path (e.g. "/api/dashboard/chart/trend?foo=1") into the mock fixture
 * key documented in docs/contracts/API.md (e.g. "dashboard-chart-trend").
 */
export function mockNameFromPath(path: string): string {
  const withoutQuery = path.split('?')[0].split('#')[0];
  const stripped = withoutQuery.replace(/^\/?api\//, '').replace(/^\/+/, '');
  return stripped.replace(/\/+$/, '').replace(/\//g, '-');
}

export function isUsingMocks(): boolean {
  return import.meta.env.VITE_USE_MOCKS === '1';
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new DOMException('The operation was aborted.', 'AbortError');
  }
}

/**
 * Yield once before sending, so a request aborted in the same tick (React
 * StrictMode mounts, unmounts and mounts again in development) never reaches the
 * server, where it would still be computed and slow the one that replaces it.
 */
async function beforeSend(signal?: AbortSignal): Promise<void> {
  await Promise.resolve();
  throwIfAborted(signal);
}

async function resolveMock<T>(path: string, signal?: AbortSignal): Promise<T> {
  throwIfAborted(signal);

  const name = mockNameFromPath(path);
  const canonicalKey = `../mocks/${name}.json`;

  const loader = mockModules[canonicalKey];
  if (!loader) {
    throw new ApiError(
      404,
      'mock_not_found',
      `Mock fixture "${name}.json" not found for path "${path}".`,
    );
  }

  const mod = await loader();
  throwIfAborted(signal);

  const payload = mod && typeof mod === 'object' && 'default' in mod ? mod.default : mod;
  return structuredClone(payload) as T;
}

function buildUrl(
  path: string,
  params?: Record<string, string | number | boolean | undefined>,
): string {
  const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;

  if (!params) return url;

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  if (!qs) return url;
  return url.includes('?') ? `${url}&${qs}` : `${url}?${qs}`;
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  try {
    const data = (await res.json()) as {
      error?: { code?: string; message?: string };
      detail?: unknown;
    };
    const code = data.error?.code ?? `http_${res.status}`;
    const detailMessage =
      typeof data.detail === 'string'
        ? data.detail
        : Array.isArray(data.detail)
          ? data.detail
              .map((entry) =>
                entry && typeof entry === 'object' && 'msg' in entry && typeof entry.msg === 'string'
                  ? entry.msg
                  : null,
              )
              .filter((msg): msg is string => msg !== null)
              .join('; ') || undefined
          : undefined;
    const message = data.error?.message ?? detailMessage ?? res.statusText;
    return new ApiError(res.status, code, message);
  } catch (err) {
    // An abort while reading the error body is still an abort, not a failed request.
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    return new ApiError(res.status, `http_${res.status}`, res.statusText || 'Request failed');
  }
}

export async function get<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if (isUsingMocks()) {
    return resolveMock<T>(path, options.signal);
  }

  await beforeSend(options.signal);
  const res = await fetch(buildUrl(path, options.params), {
    method: 'GET',
    headers: {
      Accept: 'application/json',
      ...options.headers,
    },
    signal: options.signal,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  options.onHeaders?.(res.headers);
  return (await res.json()) as T;
}

export async function post<T, B = unknown>(
  path: string,
  body?: B,
  options: RequestOptions = {},
): Promise<T> {
  if (isUsingMocks()) {
    return resolveMock<T>(path, options.signal);
  }

  await beforeSend(options.signal);
  const res = await fetch(buildUrl(path, options.params), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      ...options.headers,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal: options.signal,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  return (await res.json()) as T;
}

export async function postForm<T>(
  path: string,
  formData: FormData,
  options: RequestOptions = {},
): Promise<T> {
  if (isUsingMocks()) {
    return resolveMock<T>(path, options.signal);
  }

  await beforeSend(options.signal);
  const res = await fetch(buildUrl(path, options.params), {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      ...options.headers,
    },
    body: formData,
    signal: options.signal,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  return (await res.json()) as T;
}

export const apiClient = {
  get,
  post,
  postForm,
  isUsingMocks,
  mockNameFromPath,
};
