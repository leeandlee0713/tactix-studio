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
