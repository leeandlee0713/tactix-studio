/**
 * Fast lookups for 60 fps board playback: per-track sorted samples, Catmull-Rom interpolation,
 * the possession timeline at any moment and the passes of a sequence.
 */
import type { TrackRow } from '../store/projectStore';

export interface TrackSeries {
  key: string;
  track_id: number;
  team: 'home' | 'away' | 'none';
  cls: TrackRow['cls'];
  jersey_num: number;
  role_slot: number;
  t: Float64Array;
  x: Float64Array;
  y: Float64Array;
  /** broadcast only: 1 where the sample was placed by the imputer (not seen by the camera) */
  inferred?: Uint8Array;
  conf?: Float32Array;
}

export interface TrackIndex {
  players: TrackSeries[];
  ball: TrackSeries | null;
}

export function buildTrackIndex(tracks: TrackRow[]): TrackIndex {
  const groups = new Map<string, TrackRow[]>();
  for (const r of tracks) {
    if (r.cls !== 'ball' && r.team === 'none') continue; // referees and unknown people never reach the board
    const key = r.cls === 'ball' ? 'ball' : `${r.team}#${r.track_id}`;
    let g = groups.get(key);
    if (!g) groups.set(key, (g = []));
    g.push(r);
  }
  const players: TrackSeries[] = [];
  let ball: TrackSeries | null = null;
  for (const [key, g] of groups) {
    g.sort((a, b) => a.t - b.t);
    const s: TrackSeries = {
      key,
      track_id: g[0].track_id,
      team: g[0].team,
      cls: g.some((r) => r.cls === 'goalkeeper') ? 'goalkeeper' : g[0].cls,
      jersey_num: g.find((r) => r.jersey_num > 0)?.jersey_num ?? -1,
      role_slot: g.find((r) => r.role_slot >= 0)?.role_slot ?? -1,
      t: Float64Array.from(g, (r) => r.t),
      x: Float64Array.from(g, (r) => r.x),
      y: Float64Array.from(g, (r) => r.y),
    };
    if (g.some((r) => r.status)) {
      s.inferred = Uint8Array.from(g, (r) => (r.status === 'inferred' ? 1 : 0));
      s.conf = Float32Array.from(g, (r) => r.conf);
    }
    if (key === 'ball') ball = s;
    else players.push(s);
  }
  return { players, ball };
}

/** Index of the last sample at or before t (-1 if none). */
export function lowerIndex(ts: Float64Array, t: number): number {
  let lo = 0;
  let hi = ts.length - 1;
  if (!ts.length || t < ts[0]) return -1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ts[mid] <= t) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

function cr(p0: number, p1: number, p2: number, p3: number, u: number) {
  const u2 = u * u;
  const u3 = u2 * u;
  return 0.5 * (2 * p1 + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 + (-p0 + 3 * p1 - 3 * p2 + p3) * u3);
}

export interface Sampled {
  x: number;
  y: number;
  /** 1 while tracked, fading towards 0.2 for up to 1 s after the player was last seen */
  alpha: number;
  ghost: boolean;
  /** broadcast: the nearest sample was inferred (off screen) */
  inferred?: boolean;
  confidence?: number;
}

function withStatus(s: TrackSeries, i: number, out: Sampled): Sampled {
  if (!s.inferred) return out;
  return { ...out, inferred: s.inferred[i] === 1, confidence: s.conf ? s.conf[i] : undefined };
}

/** Catmull-Rom position at t; gaps over maxGap seconds are not bridged (the marker turns into a ghost). */
export function sampleSeries(s: TrackSeries, t: number, maxGap = 0.8, ghostSec = 1.0): Sampled | null {
  const n = s.t.length;
  const i = lowerIndex(s.t, t);
  if (i < 0) return null;
  if (i >= n - 1 || s.t[i + 1] - s.t[i] > maxGap) {
    const dt = t - s.t[i];
    if (dt <= 1e-6) return withStatus(s, i, { x: s.x[i], y: s.y[i], alpha: 1, ghost: false });
    if (dt > ghostSec) return null;
    return withStatus(s, i, { x: s.x[i], y: s.y[i], alpha: Math.max(0.2, 0.7 - dt * 0.5), ghost: true });
  }
  const i0 = i > 0 && s.t[i] - s.t[i - 1] <= maxGap ? i - 1 : i;
  const i3 = i + 2 < n && s.t[i + 2] - s.t[i + 1] <= maxGap ? i + 2 : i + 1;
  const u = (t - s.t[i]) / (s.t[i + 1] - s.t[i]);
  return withStatus(s, u < 0.5 ? i : i + 1, {
    x: cr(s.x[i0], s.x[i], s.x[i + 1], s.x[i3], u),
    y: cr(s.y[i0], s.y[i], s.y[i + 1], s.y[i3], u),
    alpha: 1,
    ghost: false,
  });
}

/** Ball positions over the last `sec` seconds (for the trail). */
export function ballTrail(ball: TrackSeries | null, t: number, sec = 2): Array<[number, number]> {
  if (!ball) return [];
  const out: Array<[number, number]> = [];
  const hi = lowerIndex(ball.t, t);
  for (let i = hi; i >= 0 && ball.t[i] >= t - sec; i--) out.unshift([ball.x[i], ball.y[i]]);
  return out;
}

/** Value of a possession-timeline series at time t; handles the compressed [t0, t1, value] form. */
export function timelineValueAt<T>(tl: any, series: string, t: number): T | null {
  if (!tl) return null;
  const vals = tl[series];
  if (!Array.isArray(vals) || !vals.length) return null;
  if (tl.compressed) {
    for (const run of vals as Array<[number, number, T]>) if (t >= run[0] - 1e-6 && t <= run[1] + 0.2) return run[2];
    return null;
  }
  const ts: number[] = tl.t ?? [];
  if (!ts.length) return null;
  let lo = 0;
  let hi = ts.length - 1;
  if (t < ts[0]) return null;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ts[mid] <= t) lo = mid;
    else hi = mid - 1;
  }
  return vals[lo] ?? null;
}

export interface PassEvent {
  t_release: number;
  t_receive: number;
  from: string;
  to: string;
  team: 'home' | 'away';
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/**
 * Passes between team-mates inside [t0, t1]: consecutive different ball carriers of the same team.
 * Positions are raw pitch metres (ball position at release and at reception).
 */
export function passesInRange(tl: any, ball: TrackSeries | null, t0: number, t1: number): PassEvent[] {
  if (!tl || tl.compressed || !Array.isArray(tl.t)) return [];
  const ts: number[] = tl.t;
  const carriers: Array<string | null> = tl.ball_carrier_id ?? [];
  const out: PassEvent[] = [];
  let last: { key: string; t: number } | null = null;
  const ballAt = (t: number): [number, number] | null => {
    if (!ball) return null;
    const s = sampleSeries(ball, t, 0.8, 0.5);
    return s ? [s.x, s.y] : null;
  };
  for (let i = 0; i < ts.length; i++) {
    const t = ts[i];
    if (t < t0 - 3 || t > t1) continue;
    const c = carriers[i];
    if (!c) continue;
    if (last && c !== last.key && c.split('#')[0] === last.key.split('#')[0] && t >= t0 && t - last.t < 4) {
      const a = ballAt(last.t);
      const b = ballAt(t);
      if (a && b && Math.hypot(b[0] - a[0], b[1] - a[1]) > 4) {
        out.push({ t_release: last.t, t_receive: t, from: last.key, to: c, team: c.split('#')[0] as 'home' | 'away', x0: a[0], y0: a[1], x1: b[0], y1: b[1] });
      }
    }
    last = { key: c, t };
  }
  return out;
}
