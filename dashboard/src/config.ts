/**\n * Single API base.\n * - In production (dashboard/dist is served by FastAPI) same-origin: API_BASE = ''.\n * - On the Vite dev server /api and /ws are proxied (vite.config.ts), so it also works same-origin.\n * - To connect to a different server, `VITE_API_BASE` (e.g. http://127.0.0.1:8099) and\n *   optionally `VITE_WS_URL` can be defined (.env.local).\n */
const rawBase = (import.meta.env.VITE_API_BASE ?? '').trim();
export const API_BASE: string = rawBase.replace(/\/+$/, '');

/** Converts a relative path (e.g. '/api/state' or '/api/projects/p1/screenshots/x.png') to a full URL. */
export function api(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE}${normalized}`;
}

/** WebSocket telemetry address. */
export function wsUrl(): string {
  const explicit = (import.meta.env.VITE_WS_URL ?? '').trim();
  if (explicit) return explicit;
  if (API_BASE) {
    return API_BASE.replace(/^http/i, 'ws') + '/ws/telemetry';
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws/telemetry`;
}

/** Default target application address for Playwright E2E (the observer server itself). */
export const DEFAULT_TARGET_URL: string = API_BASE || (typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8099');

/** The host:port label to show in the connection badge. */
export function wsHostLabel(): string {
  try {
    const u = new URL(wsUrl(), window.location.href);
    return u.port ? `${u.hostname}:${u.port}` : u.host;
  } catch {
    return window.location.host;
  }
}
