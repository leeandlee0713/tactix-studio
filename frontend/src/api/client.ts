const BACKEND_URL_KEY = 'tactix_backend_url';

export function getSavedBackendUrl(): string {
  try {
    return localStorage.getItem(BACKEND_URL_KEY) ?? '';
  } catch {
    return '';
  }
}

export function saveBackendUrl(url: string): void {
  try {
    const clean = url.trim().replace(/\/+$/, '');
    if (clean) localStorage.setItem(BACKEND_URL_KEY, clean);
    else localStorage.removeItem(BACKEND_URL_KEY);
  } catch {
    // ignore storage errors in private mode
  }
}

/** The server the app is talking to right now (found by serverDiscovery), not the saved preference. */
let activeBase = '';

export function setActiveBackend(url: string): void {
  activeBase = url.trim().replace(/\/+$/, '');
}

export function getActiveBackend(): string {
  return activeBase;
}

function apiUrl(path: string): string {
  return activeBase ? `${activeBase}${path}` : path;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), init);
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => apiFetch<{ status: string }>('/health'),

  loadDemo: (formation: string, durationSec = 30) =>
    apiFetch<{ job_id: string; project_id: string; stage: string; metrics: any }>(
      `/api/jobs/demo?formation=${encodeURIComponent(formation)}&duration_sec=${durationSec}`,
      { method: 'POST' },
    ),

  uploadVideo: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return apiFetch<{ job_id: string; project_id: string; stage: string }>('/api/jobs/upload', {
      method: 'POST',
      body: fd,
    });
  },

  startYoutube: (url: string, start_sec: number, end_sec: number) =>
    apiFetch<{ job_id: string; project_id: string; stage: string }>('/api/jobs/youtube', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, start_sec, end_sec }),
    }),

  /** 90-minute broadcast analysis (chunked results, tactix.broadcast/1) */
  analyzeBroadcast: (
    src: { file?: File; youtubeUrl?: string },
    opts: { mode?: 'broadcast_90m' | 'tactical_cam'; sampleFps?: number; homeFormation?: string; awayFormation?: string; secondHalfStart?: number } = {},
  ) => {
    const fd = new FormData();
    if (src.file) fd.append('file', src.file);
    if (src.youtubeUrl) fd.append('youtube_url', src.youtubeUrl);
    fd.append('mode', opts.mode ?? 'broadcast_90m');
    fd.append('sample_fps', String(opts.sampleFps ?? 5));
    if (opts.homeFormation) fd.append('home_formation', opts.homeFormation);
    if (opts.awayFormation) fd.append('away_formation', opts.awayFormation);
    if (opts.secondHalfStart != null) fd.append('second_half_start', String(opts.secondHalfStart));
    return apiFetch<{ job_id: string; project_id: string; stage: string }>('/api/jobs/analyze', { method: 'POST', body: fd });
  },
  broadcastStatus: (jobId: string) =>
    apiFetch<{ stage: string; progress: number; message: string; eta_sec: number; chunks_ready: number; n_chunks: number | null; error: string | null }>(
      `/api/jobs/${jobId}/status`,
    ),
  broadcastMeta: (jobId: string) => apiFetch<any>(`/api/jobs/${jobId}/meta`),
  /** null while the chunk is still being analysed (HTTP 425) */
  broadcastChunk: async (jobId: string, idx: number): Promise<any | null> => {
    const res = await fetch(apiUrl(`/api/jobs/${jobId}/chunks/${idx}`));
    if (res.status === 425) return null;
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    return res.json();
  },

  getJob: (jobId: string) => apiFetch<any>(`/api/jobs/${jobId}`),
  cancelJob: (jobId: string) => apiFetch<any>(`/api/jobs/${jobId}`, { method: 'DELETE' }),
  getResult: (jobId: string) => apiFetch<{ job: any; metrics: any; project_state: any }>(`/api/jobs/${jobId}/result`),

  getTracks: (jobId: string, fromSec?: number, toSec?: number) => {
    const qs = new URLSearchParams();
    if (fromSec !== undefined) qs.set('from', String(fromSec));
    if (toSec !== undefined) qs.set('to', String(toSec));
    return apiFetch<{ job_id: string; count: number; tracks: any[] }>(`/api/jobs/${jobId}/tracks?${qs.toString()}`);
  },

  calibrate: (jobId: string, payload: { t: number; image_pts: number[][]; pitch_pts: number[][] }) =>
    apiFetch<any>(`/api/jobs/${jobId}/calibration`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  recalculate: (jobId: string, patch: any) =>
    apiFetch<{ job_id: string; metrics: any }>(`/api/jobs/${jobId}/recalculate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  exportVideo: (jobId: string, layers: any[]) =>
    apiFetch<{ job_id: string; output_path: string; download_url: string; frames_written: number; encoder: string }>(
      `/api/jobs/${jobId}/export-video`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ layers }),
      },
    ),

  exportProjectState: (projectId: string) =>
    apiFetch<any>(`/api/projects/state?project_id=${encodeURIComponent(projectId)}`),

  importProjectState: (state: any) =>
    apiFetch<{ ok: boolean; project_id: string; state: any }>('/api/projects/state', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(state),
    }),

  previewTeams: (jobId: string) =>
    apiFetch<{ ready: boolean; home_key: string | null; confirmed: boolean; teams: Array<{ key: string; hex: string; share?: number; thumbs?: string[] }> }>(
      `/api/jobs/${jobId}/preview-teams`,
    ),
  setTeamSetup: (jobId: string, homeKey: string) =>
    apiFetch<any>(`/api/jobs/${jobId}/team-setup`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ home_key: homeKey }),
    }),
  updateYtDlp: () => apiFetch<{ ok: boolean; output: string }>('/api/tools/ytdlp-update', { method: 'POST' }),
};
