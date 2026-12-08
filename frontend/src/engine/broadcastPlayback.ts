/** Broadcast playback helpers: shot segments, the hold during close-ups / replays, chunk -> board rows. */
import type { TrackRow } from '../store/projectStore';
import type { BroadcastChunk, BroadcastFrame, BroadcastMeta, ShotSegment } from './broadcastTypes';
import type { FrameMetaRow } from './homography';

const ID3: any = [
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
];

export const isTactical = (s: ShotSegment | null | undefined) => !s || s.shot_type === 'MAIN_WIDE';

export function segmentAt(segs: ShotSegment[], t: number): ShotSegment | null {
  let lo = 0;
  let hi = segs.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (segs[mid].end <= t) lo = mid + 1;
    else if (segs[mid].start > t) hi = mid - 1;
    else return segs[mid];
  }
  return null;
}

export function chunkIndexAt(meta: BroadcastMeta, t: number): number {
  return Math.max(0, Math.min(meta.n_chunks - 1, Math.floor(t / meta.chunk_sec)));
}

/**
 * Board time for video time t: inside a close-up / replay the board keeps the last tactical moment.
 * Returns the time to draw and the segment being held (null when the camera is on the main wide shot).
 */
export function holdTime(meta: BroadcastMeta, t: number): { t: number; held: ShotSegment | null } {
  const seg = segmentAt(meta.segments, t);
  if (isTactical(seg)) return { t, held: null };
  // walk back over consecutive non-tactical shots (close-up followed by replay)
  let i = meta.segments.indexOf(seg as ShotSegment);
  while (i > 0 && !isTactical(meta.segments[i - 1])) i--;
  const start = meta.segments[i]?.start ?? (seg as ShotSegment).start;
  return { t: Math.max(0, start - 0.05), held: seg };
}

/** With 'skip non-tactical cuts' on: where playback should continue from (null = stay). */
export function skipTarget(meta: BroadcastMeta, t: number): number | null {
  let seg = segmentAt(meta.segments, t);
  if (isTactical(seg)) return null;
  let i = meta.segments.indexOf(seg as ShotSegment);
  while (i < meta.segments.length && !isTactical(meta.segments[i])) i++;
  return i < meta.segments.length ? meta.segments[i].start + 0.01 : meta.duration_sec;
}

/** Frame at or just before t (binary search). */
export function frameAt(chunk: BroadcastChunk | undefined, t: number): BroadcastFrame | null {
  if (!chunk || !chunk.frames.length) return null;
  const f = chunk.frames;
  let lo = 0;
  let hi = f.length - 1;
  if (t < f[0].t) return null;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (f[mid].t <= t) lo = mid;
    else hi = mid - 1;
  }
  return f[lo];
}

/** Last tactical (MAIN_WIDE) frame at or before t, searching back up to `maxBack` frames. */
export function tacticalFrameAt(chunk: BroadcastChunk | undefined, t: number, maxBack = 300): BroadcastFrame | null {
  if (!chunk) return null;
  const f = frameAt(chunk, t);
  if (!f) return null;
  let i = chunk.frames.indexOf(f);
  for (let k = 0; i >= 0 && k < maxBack; i--, k++) if (chunk.frames[i].shot_type === 'MAIN_WIDE') return chunk.frames[i];
  return null;
}

export interface ObservationCount {
  observed: number;
  inferred: number;
  total: number;
}

export function observationCount(frame: BroadcastFrame | null): ObservationCount {
  if (!frame) return { observed: 0, inferred: 0, total: 0 };
  let o = 0;
  let inf = 0;
  for (const p of frame.players) {
    if (p.status === 'observed') o++;
    else inf++;
  }
  return { observed: o, inferred: inf, total: o + inf };
}

/** Rows the board / metrics engine understand. Only tactical frames carry players. */
export function chunkToRows(chunk: BroadcastChunk): { rows: TrackRow[]; frames: FrameMetaRow[] } {
  const rows: TrackRow[] = [];
  const frames: FrameMetaRow[] = [];
  for (const f of chunk.frames) {
    if (f.shot_type !== 'MAIN_WIDE' || !f.players.length) continue;
    let vh = 0;
    let va = 0;
    for (const p of f.players) {
      if (p.status === 'observed') p.team === 'home' ? vh++ : va++;
      rows.push({
        t: f.t,
        period: f.period ?? 1,
        track_id: p.id,
        role_slot: p.slot ?? -1,
        jersey_num: p.jersey ?? -1,
        cls: p.role === 'GK' ? 'goalkeeper' : 'player',
        team: p.team,
        x: p.x,
        y: p.y,
        px_x: 0,
        px_y: 0,
        conf: p.confidence,
        interpolated: p.status === 'inferred',
        airborne_suspected: false,
        status: p.status,
      });
    }
    if (f.ball)
      rows.push({
        t: f.t,
        period: f.period ?? 1,
        track_id: -1,
        role_slot: -1,
        jersey_num: -1,
        cls: 'ball',
        team: 'none',
        x: f.ball.x,
        y: f.ball.y,
        px_x: 0,
        px_y: 0,
        conf: f.ball.confidence,
        interpolated: f.ball.status === 'inferred',
        airborne_suspected: false,
        status: f.ball.status,
      });
    frames.push({ t: f.t, scene_cut: false, homography_quality: f.homography_confidence, H: ID3, visible_home: vh, visible_away: va });
  }
  return { rows, frames };
}

export function hms(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

/** "1:02:03", "62:03", "45" (minutes) or "45:00" -> seconds; null when unreadable. */
export function parseHms(text: string): number | null {
  const t = text.trim();
  if (!t) return null;
  const parts = t.split(':').map((p) => p.trim());
  if (parts.some((p) => !/^\d+(\.\d+)?$/.test(p))) return null;
  const n = parts.map(Number);
  if (n.length === 1) return n[0] * 60;
  if (n.length === 2) return n[0] * 60 + n[1];
  if (n.length === 3) return n[0] * 3600 + n[1] * 60 + n[2];
  return null;
}

/**
 * Distance and sprints of one team from broadcast rows. Only observed-to-observed steps count (inferred positions
 * are not measurements), so the figures cover the time each player was on screen: estimates for reference only.
 */
export function loadEstimate(rows: TrackRow[], team: 'home' | 'away', sprintMs = 7): { distanceKm: number; sprints: number; observedSec: number } {
  const byId = new Map<number, TrackRow[]>();
  for (const r of rows) {
    if (r.team !== team || r.cls === 'ball') continue;
    let g = byId.get(r.track_id);
    if (!g) byId.set(r.track_id, (g = []));
    g.push(r);
  }
  let dist = 0;
  let sprints = 0;
  let obsSec = 0;
  for (const g of byId.values()) {
    g.sort((a, b) => a.t - b.t);
    let fast = 0;
    for (let i = 1; i < g.length; i++) {
      const a = g[i - 1];
      const b = g[i];
      const dt = b.t - a.t;
      if (dt <= 0 || dt > 0.5 || a.status === 'inferred' || b.status === 'inferred') {
        fast = 0;
        continue;
      }
      const d = Math.hypot(b.x - a.x, b.y - a.y);
      const v = d / dt;
      if (v > 11) continue; // tracking jump, not running
      dist += d;
      obsSec += dt;
      if (v >= sprintMs) {
        fast += dt;
        if (fast >= 1 && fast - dt < 1) sprints++;
      } else fast = 0;
    }
  }
  return { distanceKm: dist / 1000, sprints, observedSec: obsSec };
}
