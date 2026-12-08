/**
 * TypeScript port of backend/app/analytics/phases.py, settled.py and vertical.py (TactiX v3).
 * Same rules and the same PHASE_CONFIG, so the browser and the server agree. See phases.py for the rules.
 */
import type { TrackRow } from '../store/projectStore';
import type { FrameMetaRow } from './homography';
import { type PhaseConfig, phaseConfig } from './phaseConfig';

export type Side = 'home' | 'away';
export type RawState = 'home' | 'away' | 'contested' | 'loose' | 'flight' | 'unknown' | 'dead';
export type Phase = 'in_possession' | 'defensive_transition' | 'out_of_possession' | 'attacking_transition' | 'dead_ball';

export const PHASES: Phase[] = ['in_possession', 'defensive_transition', 'out_of_possession', 'attacking_transition', 'dead_ball'];
export const PHASE_LABEL_KO: Record<Exclude<Phase, 'dead_ball'>, string> = {
  in_possession: '공격장면',
  out_of_possession: '수비장면',
  attacking_transition: '공격전환',
  defensive_transition: '수비전환',
};
const OTHER: Record<Side, Side> = { home: 'away', away: 'home' };

export interface Turnover {
  t: number;
  kind: 'won' | 'lost';
  x: number;
  y: number;
  x_team: number;
  y_team: number;
  zone: 'low' | 'mid' | 'high';
  by: string | null;
}
export interface Sequence {
  id: string;
  phase: Exclude<Phase, 'dead_ball'>;
  t_start: number;
  t_end: number;
  label: string;
}
export interface SettledPlayer {
  key: string;
  is_gk: boolean;
  x: number;
  y: number;
  vx: number;
  vy: number;
  presence: number;
}
export interface SettledFormation {
  shape: string | null;
  frames_used: number;
  seconds_used?: number;
  fallback: boolean;
  centroid: { x: number; y: number; vx: number; vy: number } | null;
  players: SettledPlayer[];
}

export function zoneOf(xTeam: number): 'low' | 'mid' | 'high' {
  return xTeam < 35 ? 'low' : xTeam < 70 ? 'mid' : 'high';
}

export function fmtMmss(t: number): string {
  const s = Math.max(0, t);
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
}

/** Team coordinates (team attacks +x) to the portrait board: attack is always upwards. */
export function toVertical(xTeam: number, yTeam: number): [number, number] {
  return [yTeam, 105 - xTeam];
}
/** Raw pitch coordinates to the portrait board for a team: a right-to-left team is rotated 180 degrees (never mirrored). */
export function rawToVertical(x: number, y: number, attacksLtr: boolean): [number, number] {
  return attacksLtr ? toVertical(x, y) : toVertical(105 - x, 68 - y);
}

export interface PhaseResult {
  t: number[];
  raw_state: RawState[];
  confirmed_owner: Array<Side | null>;
  ball_carrier_id: Array<string | null>;
  phases: Record<Side, Phase[]>;
  turnovers: Record<Side, Turnover[]>;
  sequences: Record<Side, Sequence[]>;
  ball_xy: Array<[number, number] | null>;
  ball_speed: number[];
  in_play: boolean[];
  summary: Record<Side, any>;
}

type P = { key: string; x: number; y: number; gk: boolean };

const median = (a: number[]) => {
  if (!a.length) return 0.1;
  const s = [...a].sort((x, y) => x - y);
  return s[s.length >> 1];
};

export class TacticalPhaseAnalyzer {
  c: PhaseConfig;
  constructor(cfg?: Partial<PhaseConfig>) {
    this.c = phaseConfig(cfg);
  }

  analyze(tracks: TrackRow[], frames: FrameMetaRow[], homeDirs: Map<number, 'ltr' | 'rtl'> = new Map([[1, 'ltr']])): PhaseResult {
    const c = this.c;
    const L = c.pitch_length_m;
    const W = c.pitch_width_m;
    const fm = frames.length ? [...frames].sort((a, b) => a.t - b.t) : Array.from(new Set(tracks.map((r) => r.t))).sort((a, b) => a - b).map((t) => ({ t } as any));
    const t = fm.map((f: any) => f.t as number);
    const n = t.length;
    const tactical = fm.map((f: any) => !f.scene_cut && (f.is_tactical_shot ?? true) && (f.homography_quality ?? 1) > 0.3);
    const idx = new Map<number, number>();
    t.forEach((tt, i) => idx.set(Math.round(tt * 1e4), i));
    const at = (tt: number) => idx.get(Math.round(tt * 1e4));
    const diffs: number[] = [];
    for (let i = 1; i < n; i++) diffs.push(t[i] - t[i - 1]);
    const dtMed = median(diffs);

    const periodOf = new Array<number>(n).fill(1);
    const perFrame: Array<Record<Side, P[]>> = Array.from({ length: n }, () => ({ home: [], away: [] }));
    let ball: Array<[number, number] | null> = new Array(n).fill(null);
    for (const r of tracks) {
      const i = at(r.t);
      if (i === undefined) continue;
      if (r.cls === 'ball') {
        if (tactical[i]) ball[i] = [r.x, r.y];
        continue;
      }
      periodOf[i] = r.period ?? 1;
      if ((r.cls === 'player' || r.cls === 'goalkeeper') && (r.team === 'home' || r.team === 'away')) {
        perFrame[i][r.team].push({ key: `${r.team}#${r.track_id}`, x: r.x, y: r.y, gk: r.cls === 'goalkeeper' });
      }
    }

    // ---- ball: gate, interpolate, smooth, velocity -----------------------------------------
    ball = this.speedGate(t, ball);
    ball = interpShortGaps(t, ball, c.ball_interp_max_gap_sec);
    const valid = ball.map((b) => b !== null);
    const win = Math.round(c.smooth_window_sec / Math.max(dtMed, 1e-3)) | 1;
    if (win >= 5) ball = smoothRuns(ball, valid, win);
    const vel = this.velocity(t, ball, valid);
    const speed = vel.map(([vx, vy]) => Math.hypot(vx, vy));

    // ---- dead ball ---------------------------------------------------------------------------
    const m = c.inplay_margin_m;
    const inPlay = ball.map((b, i) => !!b && tactical[i] && b[0] >= -m && b[0] <= L + m && b[1] >= -m && b[1] <= W + m);
    for (let i = 0; i < n; ) {
      if (valid[i] || !tactical[i]) {
        i++;
        continue;
      }
      let j = i;
      while (j < n && !valid[j] && tactical[j]) j++;
      if (i > 0 && inPlay[i - 1] && t[j - 1] - t[i] < c.deadball_duration_sec) for (let k = i; k < j; k++) inPlay[k] = true;
      i = j;
    }
    const ballFf: Array<[number, number] | null> = [...ball];
    for (let k = 1; k < n; k++) if (!ballFf[k]) ballFf[k] = ballFf[k - 1];
    for (let i = 0; i < n; ) {
      if (!(valid[i] && speed[i] <= c.deadball_speed_mps)) {
        i++;
        continue;
      }
      let j = i;
      while (j < n && valid[j] && speed[j] <= c.deadball_speed_mps) j++;
      if (t[j - 1] - t[i] >= c.deadball_duration_sec) for (let k = i; k < j; k++) inPlay[k] = false;
      i = j;
    }

    // ---- raw state + touches -----------------------------------------------------------------
    const raw: RawState[] = [];
    const nearest: Array<[Side | null, string | null]> = [];
    const touch: Array<[Side, string | null] | null> = [];
    let prevV: [number, number] | null = null;
    for (let k = 0; k < n; k++) {
      if (!inPlay[k]) {
        raw.push('dead');
        nearest.push([null, null]);
        touch.push(null);
        prevV = null;
        continue;
      }
      if (!valid[k]) {
        raw.push('unknown');
        nearest.push([null, null]);
        touch.push(null);
        prevV = null;
        continue;
      }
      const [bx, by] = ball[k]!;
      const best: Record<Side, [number, string | null]> = { home: [Infinity, null], away: [Infinity, null] };
      for (const tm of ['home', 'away'] as Side[]) {
        for (const p of perFrame[k][tm]) {
          const d = Math.hypot(p.x - bx, p.y - by);
          if (d < best[tm][0]) best[tm] = [d, p.key];
        }
      }
      const dh = best.home[0];
      const da = best.away[0];
      const nearTeam: Side = dh <= da ? 'home' : 'away';
      const [nearD, nearKey] = best[nearTeam];
      let state: RawState;
      if (dh <= c.contested_radius_m && da <= c.contested_radius_m && Math.abs(dh - da) < c.contested_diff_m) state = 'contested';
      else if (nearD <= c.control_radius_m) state = nearTeam;
      else if (dh > c.contested_radius_m && da > c.contested_radius_m && speed[k] < c.loose_ball_max_speed_mps) state = 'loose';
      else state = 'flight';
      raw.push(state);
      const close = nearD <= c.contested_radius_m;
      nearest.push([close ? nearTeam : null, close ? nearKey : null]);
      let tv: [Side, string | null] | null = null;
      const v = vel[k];
      if (prevV && close) {
        const dv = Math.hypot(v[0] - prevV[0], v[1] - prevV[1]);
        const n1 = Math.hypot(...prevV);
        const n2 = Math.hypot(...v);
        let ang = 0;
        if (n1 > 1 && n2 > 1) ang = (Math.acos(Math.max(-1, Math.min(1, (v[0] * prevV[0] + v[1] * prevV[1]) / (n1 * n2)))) * 180) / Math.PI;
        if (dv >= c.touch_dv_mps || ang >= c.touch_angle_deg) tv = [nearTeam, nearKey];
      }
      touch.push(tv);
      prevV = v;
    }

    const { owner, carrier, turnoversRaw } = this.confirmOwnership(t, raw, nearest, touch);

    // ---- phases per team ---------------------------------------------------------------------
    const phases = {} as Record<Side, Phase[]>;
    const turnovers: Record<Side, Turnover[]> = { home: [], away: [] };
    for (const tm of ['home', 'away'] as Side[]) {
      const flip = periodOf.map((p) => ((homeDirs.get(p) ?? 'ltr') === 'rtl') === (tm === 'home'));
      const bxt = ballFf.map((b, k) => (b ? (flip[k] ? L - b[0] : b[0]) : NaN));
      const byt = ballFf.map((b, k) => (b ? (flip[k] ? W - b[1] : b[1]) : NaN));
      const teamX = (k: number, x: number) => (flip[k] ? L - x : x);
      phases[tm] = this.phaseFsm(tm, t, inPlay, owner, bxt, speed, perFrame, teamX);
      for (const ev of turnoversRaw) {
        const k = ev.i;
        const kind = ev.to === tm ? 'won' : 'lost';
        const b = ballFf[k] ?? [NaN, NaN];
        turnovers[tm].push({
          t: r2(t[k]),
          kind,
          x: r2(b[0]),
          y: r2(b[1]),
          x_team: r2(bxt[k]),
          y_team: r2(byt[k]),
          zone: zoneOf(bxt[k]),
          by: kind === 'won' ? ev.by : ev.fromKey,
        });
      }
    }
    const sequences = { home: this.sequences(t, phases.home, 'home'), away: this.sequences(t, phases.away, 'away') };
    const res: PhaseResult = {
      t,
      raw_state: raw,
      confirmed_owner: owner,
      ball_carrier_id: carrier,
      phases,
      turnovers,
      sequences,
      ball_xy: ball,
      ball_speed: speed,
      in_play: inPlay,
      summary: { home: {}, away: {} },
    };
    res.summary = this.summary(res, dtMed);
    return res;
  }

  private speedGate(t: number[], ball: Array<[number, number] | null>) {
    const out = [...ball];
    let last = -1;
    for (let i = 0; i < t.length; i++) {
      const b = out[i];
      if (!b) continue;
      if (last >= 0) {
        const dt = Math.max(1e-3, t[i] - t[last]);
        const lb = out[last]!;
        if (Math.hypot(b[0] - lb[0], b[1] - lb[1]) / dt > this.c.ball_max_valid_speed_mps) {
          out[i] = null;
          continue;
        }
      }
      last = i;
    }
    return out;
  }

  private velocity(t: number[], xy: Array<[number, number] | null>, valid: boolean[]): Array<[number, number]> {
    const n = t.length;
    const v: Array<[number, number]> = Array.from({ length: n }, () => [0, 0]);
    const diffs: number[] = [];
    for (let i = 1; i < n; i++) diffs.push(t[i] - t[i - 1]);
    const half = Math.max(this.c.velocity_dt_sec / 2, median(diffs) * 1.01);
    for (let i = 0; i < n; i++) {
      if (!valid[i]) continue;
      let a = i;
      while (a > 0 && valid[a - 1] && t[i] - t[a - 1] <= half + 1e-6) a--;
      let b = i;
      while (b < n - 1 && valid[b + 1] && t[b + 1] - t[i] <= half + 1e-6) b++;
      if (b > a) v[i] = [(xy[b]![0] - xy[a]![0]) / (t[b] - t[a]), (xy[b]![1] - xy[a]![1]) / (t[b] - t[a])];
    }
    return v;
  }

  private confirmOwnership(t: number[], raw: RawState[], nearest: Array<[Side | null, string | null]>, touch: Array<[Side, string | null] | null>) {
    const c = this.c;
    const n = t.length;
    const owner: Array<Side | null> = new Array(n).fill(null);
    const carrier: Array<string | null> = new Array(n).fill(null);
    const turnoversRaw: Array<{ i: number; from: Side; to: Side; fromKey: string | null; by: string | null }> = [];
    let cur: Side | null = null;
    let lastOwnTouchT = -Infinity;
    let cand: Side | null = null;
    let candStart = 0;
    let candCtrlSince: number | null = null;
    let candTouchers = new Set<string>();
    let lastOwnerKey: string | null = null;
    let deadSinceOwner = false;

    for (let k = 0; k < n; k++) {
      const st = raw[k];
      if (st === 'dead') {
        cur = null;
        cand = null;
        candCtrlSince = null;
        candTouchers = new Set();
        deadSinceOwner = true;
        continue;
      }
      const teamCtrl: Side | null = st === 'home' || st === 'away' ? st : null;
      const tch = touch[k];
      if (cur !== null && (teamCtrl === cur || (tch && tch[0] === cur))) {
        lastOwnTouchT = t[k];
        cand = null;
        candCtrlSince = null;
        candTouchers = new Set();
        lastOwnerKey = nearest[k][1] ?? lastOwnerKey;
      }
      let challenger: Side | null = null;
      if (teamCtrl && teamCtrl !== cur) challenger = teamCtrl;
      else if (tch && tch[0] && tch[0] !== cur) challenger = tch[0];
      if (challenger) {
        if (cand !== challenger) {
          cand = challenger;
          candStart = k;
          candCtrlSince = null;
          candTouchers = new Set();
        }
        if (teamCtrl === challenger) candCtrlSince = candCtrlSince ?? t[k];
        else candCtrlSince = null;
        if (tch && tch[0] === challenger && tch[1]) candTouchers.add(tch[1]);
        const ctrlTime = candCtrlSince !== null ? t[k] - candCtrlSince : 0;
        const ok = cur === null ? ctrlTime >= c.ownership_confirm_sec || candTouchers.size > 0 : ctrlTime >= c.turnover_confirm_sec || candTouchers.size >= 2;
        if (ok) {
          const prev = cur;
          cur = challenger;
          for (let j = candStart; j <= k; j++) owner[j] = cur;
          if (prev !== null && !deadSinceOwner) {
            turnoversRaw.push({ i: candStart, from: prev, to: cur, fromKey: lastOwnerKey, by: nearest[candStart][1] });
          } else if (prev === null && !deadSinceOwner) {
            let lastTeam: Side | null = null;
            for (let j = candStart - 1; j >= 0; j--)
              if (owner[j] !== null) {
                lastTeam = owner[j];
                break;
              }
            if (lastTeam !== null && lastTeam !== cur) turnoversRaw.push({ i: candStart, from: OTHER[cur], to: cur, fromKey: lastOwnerKey, by: nearest[candStart][1] });
          }
          deadSinceOwner = false;
          lastOwnTouchT = t[k];
          lastOwnerKey = nearest[k][1];
          cand = null;
          candCtrlSince = null;
          candTouchers = new Set();
        }
      } else if (teamCtrl === null && st !== 'flight') {
        candCtrlSince = null;
      }
      if (cur !== null && t[k] - lastOwnTouchT > c.pass_bridge_max_sec) cur = null;
      owner[k] = owner[k] ?? cur;
      if (owner[k] !== null && nearest[k][0] === owner[k] && raw[k] === owner[k]) carrier[k] = nearest[k][1];
    }
    return { owner, carrier, turnoversRaw };
  }

  private phaseFsm(
    tm: Side,
    t: number[],
    inPlay: boolean[],
    owner: Array<Side | null>,
    bxt: number[],
    speed: number[],
    perFrame: Array<Record<Side, P[]>>,
    teamX: (k: number, x: number) => number,
  ): Phase[] {
    const c = this.c;
    const out: Phase[] = [];
    let phase: Phase = 'out_of_possession';
    let since = 0;
    let lastOwner: Side | null = null;
    let afterDead = false;
    for (let k = 0; k < t.length; k++) {
      if (!inPlay[k]) {
        out.push('dead_ball');
        lastOwner = null;
        afterDead = true;
        continue;
      }
      const ow = owner[k];
      const prevPhase = out.length ? out[out.length - 1] : null;
      if (ow !== null && ow !== lastOwner && afterDead) {
        // a restart (throw-in, goal kick, free kick) is not a transition
        phase = ow === tm ? 'in_possession' : 'out_of_possession';
        since = t[k];
        lastOwner = ow;
        afterDead = false;
      } else if (ow !== null && ow !== lastOwner) {
        if (ow === tm) {
          phase =
            lastOwner === OTHER[tm] || (lastOwner === null && (prevPhase === 'out_of_possession' || prevPhase === 'defensive_transition'))
              ? 'attacking_transition'
              : 'in_possession';
        } else {
          phase =
            lastOwner === tm || (lastOwner === null && (prevPhase === 'in_possession' || prevPhase === 'attacking_transition'))
              ? 'defensive_transition'
              : 'out_of_possession';
        }
        since = t[k];
        lastOwner = ow;
      } else if (ow === null && lastOwner === null && (prevPhase === null || prevPhase === 'dead_ball')) {
        if (phase !== 'in_possession' && phase !== 'out_of_possession') phase = 'out_of_possession';
      }
      if (phase === 'attacking_transition') {
        const elapsed = t[k] - since;
        let ended = elapsed >= c.transition_max_sec || bxt[k] >= c.attack_box_x_m;
        if (!ended && elapsed >= c.attack_slowdown_window_sec) {
          let j = k;
          while (j > 0 && t[k] - t[j - 1] <= c.attack_slowdown_window_sec) j--;
          if (bxt[k] - bxt[j] < c.attack_slowdown_dx_m && speed[k] < c.attack_slowdown_ball_mps) ended = true;
        }
        if (ended) phase = 'in_possession';
      } else if (phase === 'defensive_transition') {
        const elapsed = t[k] - since;
        let behind = 0;
        for (const p of perFrame[k][tm]) if (!p.gk && teamX(k, p.x) <= bxt[k] + c.def_recovery_behind_ball_margin_m) behind++;
        if (elapsed >= c.transition_max_sec || behind >= c.def_recovery_min_players) phase = 'out_of_possession';
      }
      out.push(phase);
    }
    return out;
  }

  private sequences(t: number[], ph: Phase[], tm: Side): Sequence[] {
    const c = this.c;
    const runs: Array<[Phase, number, number]> = [];
    ph.forEach((p, k) => {
      const last = runs[runs.length - 1];
      if (last && last[0] === p) last[2] = k;
      else runs.push([p, k, k]);
    });
    const merged: Array<[Phase, number, number]> = [];
    for (const r of runs) {
      if (r[0] === 'dead_ball') {
        merged.push(r);
        continue;
      }
      const a = merged[merged.length - 2];
      const b = merged[merged.length - 1];
      if (a && b && a[0] === r[0] && b[0] !== 'dead_ball' && t[r[1]] - t[a[2]] <= c.sequence_merge_gap_sec) {
        merged.pop();
        merged[merged.length - 1][2] = r[2];
      } else merged.push(r);
    }
    const out: Sequence[] = [];
    const counts: Record<string, number> = {};
    for (const [p, a, b] of merged) {
      if (p === 'dead_ball') continue;
      const t0 = t[a];
      const t1 = b + 1 < t.length ? t[b + 1] : t[b];
      if (t1 - t0 < c.min_sequence_sec) continue;
      counts[p] = (counts[p] ?? 0) + 1;
      out.push({
        id: `${tm}-${p}-${counts[p]}`,
        phase: p,
        t_start: r2(t0),
        t_end: r2(t1),
        label: `${fmtMmss(t0)}-${fmtMmss(t1)}_${PHASE_LABEL_KO[p]}${counts[p]}`,
      });
    }
    return out;
  }

  private summary(r: PhaseResult, dt: number) {
    const out: Record<Side, any> = { home: {}, away: {} };
    for (const tm of ['home', 'away'] as Side[]) {
      const secs: Record<string, number> = Object.fromEntries(PHASES.map((p) => [p, 0]));
      for (const p of r.phases[tm]) secs[p] += dt;
      const tos = r.turnovers[tm];
      const won = tos.filter((e) => e.kind === 'won');
      out[tm] = {
        phase_sec: Object.fromEntries(Object.entries(secs).map(([k, v]) => [k, Math.round(v * 10) / 10])),
        turnovers_won: won.length,
        turnovers_lost: tos.length - won.length,
        won_by_zone: { low: won.filter((e) => e.zone === 'low').length, mid: won.filter((e) => e.zone === 'mid').length, high: won.filter((e) => e.zone === 'high').length },
        sequences: r.sequences[tm].length,
      };
    }
    return out;
  }
}

function r2(v: number) {
  return Math.round(v * 100) / 100;
}

function interpShortGaps(t: number[], xy: Array<[number, number] | null>, maxGap: number) {
  const out = [...xy];
  let last = -1;
  for (let i = 0; i < t.length; i++) {
    if (!xy[i]) continue;
    if (last >= 0 && i - last > 1 && t[i] - t[last] <= maxGap + 1e-6) {
      const a = xy[last]!;
      const b = xy[i]!;
      for (let k = last + 1; k < i; k++) {
        const w = (t[k] - t[last]) / (t[i] - t[last]);
        out[k] = [a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w];
      }
    }
    last = i;
  }
  return out;
}

/** Centred moving average on each valid run (the server uses Savitzky-Golay; same window). */
function smoothRuns(xy: Array<[number, number] | null>, valid: boolean[], win: number) {
  const out = [...xy];
  const h = win >> 1;
  for (let i = 0; i < xy.length; ) {
    if (!valid[i]) {
      i++;
      continue;
    }
    let j = i;
    while (j < xy.length && valid[j]) j++;
    if (j - i >= win) {
      for (let k = i; k < j; k++) {
        const a = Math.max(i, k - h);
        const b = Math.min(j - 1, k + h);
        let sx = 0;
        let sy = 0;
        for (let q = a; q <= b; q++) {
          sx += xy[q]![0];
          sy += xy[q]![1];
        }
        out[k] = [sx / (b - a + 1), sy / (b - a + 1)];
      }
    }
    i = j;
  }
  return out;
}

// ------------------------------------------------------------------------------------------------
// Settled formation
// ------------------------------------------------------------------------------------------------

export interface TeamRow {
  t: number;
  key: string;
  x: number;
  y: number;
  gk: boolean;
}

export function settledFormation(
  rows: TeamRow[],
  phaseByT: Map<number, Phase>,
  phase: Phase,
  ballSpeedByT: Map<number, number>,
  classify: (pts: Array<[number, number]>) => { string: string | null },
  cfg?: Partial<PhaseConfig>,
): SettledFormation {
  const c = phaseConfig(cfg);
  const empty: SettledFormation = { shape: null, frames_used: 0, fallback: false, centroid: null, players: [] };
  if (!rows.length) return empty;
  const key4 = (tt: number) => Math.round(tt * 1e4);

  // velocities per track over ~velocity_dt_sec (at least two frame steps)
  const ts = Array.from(new Set(rows.map((r) => r.t))).sort((a, b) => a - b);
  const diffs: number[] = [];
  for (let i = 1; i < ts.length; i++) diffs.push(ts[i] - ts[i - 1]);
  const dtMed = median(diffs);
  const vdt = Math.max(c.velocity_dt_sec, 2.02 * dtMed);
  const byKey = new Map<string, TeamRow[]>();
  for (const r of rows) {
    if (!byKey.has(r.key)) byKey.set(r.key, []);
    byKey.get(r.key)!.push(r);
  }
  const vel = new Map<TeamRow, [number, number]>();
  for (const g of byKey.values()) {
    g.sort((a, b) => a.t - b.t);
    let a = 0;
    let b = 0;
    for (let i = 0; i < g.length; i++) {
      while (a < i && g[a].t < g[i].t - vdt / 2 - 1e-9) a++;
      while (b + 1 < g.length && g[b + 1].t <= g[i].t + vdt / 2 + 1e-9) b++;
      if (b < i) b = i;
      const dt = g[b].t - g[a].t;
      vel.set(g[i], dt > 1e-6 ? [(g[b].x - g[a].x) / dt, (g[b].y - g[a].y) / dt] : [0, 0]);
    }
  }
  const sel = rows.filter((r) => phaseByT.get(key4(r.t)) === phase);
  if (!sel.length) return empty;
  const byT = new Map<number, TeamRow[]>();
  for (const r of sel) {
    if (!byT.has(r.t)) byT.set(r.t, []);
    byT.get(r.t)!.push(r);
  }
  const frames = Array.from(byT.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([tt, g]) => {
      const sp = g.map((r) => Math.hypot(...vel.get(r)!));
      const vTeam = sp.reduce((s, v) => s + v, 0) / g.length;
      const vxs = g.map((r) => vel.get(r)![0]);
      const mvx = vxs.reduce((s, v) => s + v, 0) / g.length;
      const field = g.filter((r) => !r.gk);
      const ys = g.map((r) => r.y);
      const fx = field.map((r) => r.x);
      return {
        t: tt,
        n: g.length,
        vTeam,
        vxStd: g.length > 1 ? Math.sqrt(vxs.reduce((s, v) => s + (v - mvx) ** 2, 0) / g.length) : 0,
        ball: ballSpeedByT.get(key4(tt)) ?? 0,
        width: Math.max(...ys) - Math.min(...ys),
        length: field.length > 1 ? Math.max(...fx) - Math.min(...fx) : 0,
        w: Math.exp(-(vTeam ** 2) / (2 * c.settled_weight_sigma_mps ** 2)),
      };
    });
  const [loW, hiW] = c.settled_width_range_m;
  const [loL, hiL] = c.settled_length_range_m;
  const ok = frames.map(
    (f) =>
      f.n >= c.settled_min_players &&
      f.vTeam <= c.settled_max_team_speed_mps &&
      f.vxStd <= c.settled_max_vx_std_mps &&
      f.ball <= c.settled_max_ball_speed_mps &&
      f.width >= loW &&
      f.width <= hiW &&
      f.length >= loL &&
      f.length <= hiL,
  );
  const fdts: number[] = [];
  for (let i = 1; i < frames.length; i++) fdts.push(frames[i].t - frames[i - 1].t);
  const dt = median(fdts);
  let keep = new Array(frames.length).fill(false);
  for (let i = 0; i < ok.length; ) {
    if (!ok[i]) {
      i++;
      continue;
    }
    let j = i;
    while (j + 1 < ok.length && ok[j + 1] && frames[j + 1].t - frames[j].t <= 2.5 * dt) j++;
    if (frames[j].t - frames[i].t + dt >= c.settled_min_duration_sec) for (let k = i; k <= j; k++) keep[k] = true;
    i = j + 1;
  }
  let fallback = false;
  if (keep.filter(Boolean).length * dt < c.settled_min_duration_sec) {
    fallback = true;
    const maxN = Math.max(...frames.map((f) => f.n));
    const cand = frames.map((f, i) => [f, i] as const).filter(([f]) => f.n >= Math.min(c.settled_min_players, maxN));
    const k = Math.max(1, Math.ceil(cand.length * c.settled_fallback_top_ratio));
    const top = new Set([...cand].sort((a, b) => b[0].w - a[0].w).slice(0, k).map(([, i]) => i));
    keep = frames.map((_, i) => top.has(i));
  }
  const chosen = frames.filter((_, i) => keep[i]);
  if (!chosen.length) return empty;

  let cw = 0;
  let cx = 0;
  let cy = 0;
  const agg = new Map<string, { w: number; rx: number; ry: number; gk: number }>();
  for (const f of chosen) {
    const g = byT.get(f.t)!;
    const mx = g.reduce((s, r) => s + r.x, 0) / g.length;
    const my = g.reduce((s, r) => s + r.y, 0) / g.length;
    cw += f.w;
    cx += f.w * mx;
    cy += f.w * my;
    for (const r of g) {
      const a = agg.get(r.key) ?? { w: 0, rx: 0, ry: 0, gk: 0 };
      a.w += f.w;
      a.rx += f.w * (r.x - mx);
      a.ry += f.w * (r.y - my);
      a.gk += f.w * (r.gk ? 1 : 0);
      agg.set(r.key, a);
    }
  }
  const cBar: [number, number] = [cx / cw, cy / cw];
  const players: SettledPlayer[] = Array.from(agg.entries())
    .sort((a, b) => b[1].w - a[1].w)
    .slice(0, 11)
    .map(([key, a]) => {
      const x = cBar[0] + a.rx / a.w;
      const y = cBar[1] + a.ry / a.w;
      const [vx, vy] = toVertical(x, y);
      return { key, is_gk: a.gk / a.w > 0.5, x: r2(x), y: r2(y), vx: r2(vx), vy: r2(vy), presence: Math.round((a.w / cw) * 1000) / 1000 };
    });
  const outfield = players.filter((p) => !p.is_gk).map((p) => [p.x, p.y] as [number, number]);
  const form = outfield.length >= 8 ? classify(outfield) : { string: null };
  const [cvx, cvy] = toVertical(...cBar);
  return {
    shape: form.string,
    frames_used: chosen.length,
    seconds_used: Math.round(chosen.length * dt * 10) / 10,
    fallback,
    centroid: { x: r2(cBar[0]), y: r2(cBar[1]), vx: r2(cvx), vy: r2(cvy) },
    players,
  };
}

// ------------------------------------------------------------------------------------------------
// v3 blocks for tactical_metrics 2.1.0 (same shape as backend/app/analytics/v3.py)
// ------------------------------------------------------------------------------------------------

export function computeV3Blocks(
  tracks: TrackRow[],
  frames: FrameMetaRow[],
  homeDirs: Map<number, 'ltr' | 'rtl'>,
  classify: (pts: Array<[number, number]>) => { string: string | null },
  projectState?: any,
  cfg?: Partial<PhaseConfig>,
): { top: Record<string, any>; teams: Record<Side, Record<string, any>> } {
  if (!tracks.length) return { top: {}, teams: { home: {}, away: {} } };
  const res = new TacticalPhaseAnalyzer(cfg).analyze(tracks, frames, homeDirs);
  const key4 = (tt: number) => Math.round(tt * 1e4);
  const top: Record<string, any> = {
    possession_timeline: {
      compressed: false,
      t: res.t.map(r2),
      raw_state: res.raw_state,
      confirmed_owner: res.confirmed_owner,
      ball_carrier_id: res.ball_carrier_id,
    },
  };
  const tactical = frames.filter((f: any) => !f.scene_cut && (f.is_tactical_shot ?? true));
  const ballTs = new Set(tracks.filter((r) => r.cls === 'ball').map((r) => key4(r.t)));
  top.shot_quality = {
    tactical_shot_ratio_pct: frames.length ? Math.round((1000 * tactical.length) / frames.length) / 10 : 0,
    homography_confidence: tactical.length ? Math.round((1000 * tactical.reduce((s, f) => s + f.homography_quality, 0)) / tactical.length) / 1000 : 0,
    ball_detection_rate_pct: tactical.length ? Math.round((1000 * tactical.filter((f) => ballTs.has(key4(f.t))).length) / tactical.length) / 10 : 0,
  };
  const colors = projectState?.team_setup?.colors;
  if (colors) top.detected_team_colors = colors;

  const ballSpeedByT = new Map(res.t.map((tt, i) => [key4(tt), res.ball_speed[i]]));
  const teams = {} as Record<Side, Record<string, any>>;
  for (const tm of ['home', 'away'] as Side[]) {
    const phaseByT = new Map(res.t.map((tt, i) => [key4(tt), res.phases[tm][i]]));
    const rows: TeamRow[] = [];
    for (const r of tracks) {
      if (r.team !== tm || (r.cls !== 'player' && r.cls !== 'goalkeeper')) continue;
      const dir = homeDirs.get(r.period ?? 1) ?? 'ltr';
      const flip = (dir === 'rtl') === (tm === 'home');
      rows.push({ t: r.t, key: `${tm}#${r.track_id}`, x: flip ? 105 - r.x : r.x, y: flip ? 68 - r.y : r.y, gk: r.cls === 'goalkeeper' });
    }
    teams[tm] = {
      phases_per_frame: res.phases[tm],
      turnovers: res.turnovers[tm],
      sequences: res.sequences[tm],
      settled_formations: {
        attack: settledFormation(rows, phaseByT, 'in_possession', ballSpeedByT, classify, cfg),
        defense: settledFormation(rows, phaseByT, 'out_of_possession', ballSpeedByT, classify, cfg),
      },
      phase_summary: res.summary[tm],
    };
  }
  return { top, teams };
}
