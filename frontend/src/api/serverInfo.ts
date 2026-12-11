/** What the server says about itself in the headers of `/api/health` (docs/deploy.md). */
export interface ServerInfo {
  /** The shared public demo: other visitors see what is uploaded. */
  demo: boolean;
  maxUploadBytes: number;
}

export const DEFAULT_SERVER_INFO: ServerInfo = { demo: false, maxUploadBytes: 50 * 1024 * 1024 };

export function serverInfoFromHeaders(headers: Headers): ServerInfo {
  const cap = Number(headers.get('X-StatLens-Max-Upload-Bytes'));
  return {
    demo: headers.get('X-StatLens-Demo') === '1',
    maxUploadBytes: cap > 0 ? cap : DEFAULT_SERVER_INFO.maxUploadBytes,
  };
}

export function formatUploadLimit(bytes: number): string {
  return `${Math.round((bytes / (1024 * 1024)) * 10) / 10} MB`;
}
