/**
 * Finds an analysis server without asking the user.
 *
 * Order: the address the user typed in settings (if any), the online server this site was built
 * with (VITE_TACTIX_SERVER_URL, a free Hugging Face Space), then a server running on this computer.
 * When none answers, the app keeps working fully in the browser and keeps looking in the background.
 */
import { getSavedBackendUrl } from './client';

export type ServerKind = 'custom' | 'online' | 'local';

export interface ServerCandidate {
  url: string;
  kind: ServerKind;
  /** an online server that sleeps when idle can take a while to wake */
  timeoutMs: number;
}

export const LOCAL_SERVER_URL = 'http://127.0.0.1:8000';

const LOCAL_SEEN_KEY = 'tactix_local_server_seen';

function clean(url: string | undefined | null): string {
  return (url ?? '').trim().replace(/\/+$/, '');
}

export function onlineServerUrl(): string {
  return clean(import.meta.env.VITE_TACTIX_SERVER_URL as string | undefined);
}

function localSeen(): boolean {
  try {
    return localStorage.getItem(LOCAL_SEEN_KEY) === '1';
  } catch {
    return false;
  }
}

function markLocalSeen(): void {
  try {
    localStorage.setItem(LOCAL_SEEN_KEY, '1');
  } catch {
    // private mode
  }
}

/**
 * The local server is only probed when this browser has used it before, when the page itself is
 * served locally, or on an explicit check ("다시 찾기", a YouTube link): Chrome asks for "local
 * network" permission on the first request to 127.0.0.1, which should not pop up for visitors who
 * never run the server.
 */
export function candidates(opts: { includeLocal?: boolean } = {}): ServerCandidate[] {
  const out: ServerCandidate[] = [];
  const custom = clean(getSavedBackendUrl());
  const online = onlineServerUrl();
  if (custom) out.push({ url: custom, kind: custom === LOCAL_SERVER_URL ? 'local' : 'custom', timeoutMs: 4000 });
  if (online) out.push({ url: online, kind: 'online', timeoutMs: 12000 });
  if (opts.includeLocal || localSeen() || isLocalPage()) {
    out.push({ url: LOCAL_SERVER_URL, kind: 'local', timeoutMs: 2500 });
  }
  const seen = new Set<string>();
  return out.filter((c) => (seen.has(c.url) ? false : (seen.add(c.url), true)));
}

function isLocalPage(): boolean {
  try {
    return ['127.0.0.1', 'localhost'].includes(window.location.hostname);
  } catch {
    return false;
  }
}

export async function probe(url: string, timeoutMs: number): Promise<boolean> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(`${url}/health`, { signal: ctl.signal, cache: 'no-store' });
    if (!r.ok) return false;
    const body = await r.json().catch(() => null);
    return body?.status === 'ok';
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

/** Probes all candidates at once and returns the first one, in priority order, that answers. */
export async function discover(opts: { includeLocal?: boolean } = {}): Promise<ServerCandidate | null> {
  const list = candidates(opts);
  if (!list.length) return null;
  const results = list.map((c) => probe(c.url, c.timeoutMs));
  for (let i = 0; i < list.length; i += 1) {
    if (await results[i]) {
      if (list[i].kind === 'local') markLocalSeen();
      return list[i];
    }
  }
  return null;
}
