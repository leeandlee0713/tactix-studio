/**
 * Scripted 60-second sample match for the browser demo (v3).
 *
 * Unlike generateSyntheticMatch (static shapes, used by the unit tests), players here move: the team in
 * possession builds up with passes, loses the ball in midfield, the opponent counters, a settled spell of
 * possession follows, a high press wins the ball back, a shot goes out for a goal kick and play restarts.
 * So the sample shows every phase, turnovers in different zones and real sequences.
 *
 * Everything is written in team coordinates (each team attacks +x) and converted to the raw frame where the
 * home team attacks left -> right.
 */
import type { TrackRow } from '../store/projectStore';
import type { FrameMetaRow } from './homography';
import { FORMATIONS, type FormationName } from './synthetic';

type Team = 'home' | 'away';
interface Touch {
  t: number; // ball arrives at the player
  team: Team;
  idx: number; // template slot
  flight?: number; // pass duration before t (default 0.9 s)
}
interface Shot {
  t: number;
  team: Team;
  out: [number, number]; // team coordinates where the ball leaves the pitch
  restartAt: number; // time the ball is placed for the restart
  restartTeam: Team;
}

const SCRIPT: Touch[] = [
  { t: 0.0, team: 'home', idx: 2 },
  { t: 1.8, team: 'home', idx: 3 },
  { t: 3.6, team: 'home', idx: 4 },
  { t: 5.6, team: 'home', idx: 7 },
  { t: 7.4, team: 'home', idx: 6 },
  { t: 9.4, team: 'home', idx: 1 },
  { t: 11.4, team: 'home', idx: 5 },
  { t: 13.4, team: 'away', idx: 9, flight: 1.0 }, // intercepted by the striker in midfield
  { t: 14.8, team: 'away', idx: 8, flight: 0.9 },
  { t: 16.4, team: 'away', idx: 10, flight: 0.9 },
  { t: 17.8, team: 'away', idx: 9, flight: 0.8 },
  { t: 19.6, team: 'away', idx: 7, flight: 1.1 },
  { t: 21.6, team: 'away', idx: 4 },
  { t: 23.6, team: 'away', idx: 3 },
  { t: 25.6, team: 'away', idx: 2 },
  { t: 27.6, team: 'away', idx: 6 },
  { t: 29.6, team: 'home', idx: 9, flight: 0.8 }, // won high up by the press
  { t: 30.8, team: 'home', idx: 10, flight: 0.7 },
  { t: 32.2, team: 'home', idx: 8, flight: 0.8 },
  { t: 33.4, team: 'home', idx: 9, flight: 0.7 },
  // shot at 33.9 (see SHOT), goal kick from 35.0
  { t: 40.2, team: 'away', idx: 2, flight: 1.0 },
  { t: 40.6, team: 'away', idx: 3 },
  { t: 42.6, team: 'away', idx: 7 },
  { t: 44.6, team: 'away', idx: 4 },
  { t: 46.6, team: 'away', idx: 8 },
  { t: 48.6, team: 'away', idx: 5 },
  { t: 50.4, team: 'home', idx: 6, flight: 0.9 }, // won in midfield
  { t: 51.8, team: 'home', idx: 9, flight: 0.8 },
  { t: 53.6, team: 'home', idx: 7, flight: 1.0 },
  { t: 55.6, team: 'home', idx: 3 },
  { t: 57.6, team: 'home', idx: 6 },
  { t: 59.4, team: 'home', idx: 4 },
];
const SHOT: Shot = { t: 34.6, team: 'home', out: [107.5, 30.0], restartAt: 35.0, restartTeam: 'away' };
const SHOT_RELEASE = 33.9;
const RESTART_TOUCH = SCRIPT.find((s) => s.t > SHOT.restartAt)!;
/** The ball lies still for the goal kick until the first pass leaves. */
const RESTART_END = RESTART_TOUCH.t - (RESTART_TOUCH.flight ?? 0.9);

function rng32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Who has the ball (scripted) at time t, and since when. */
function ownerAt(t: number): { team: Team | null; since: number } {
  if (t >= SHOT_RELEASE && t < RESTART_END) return { team: null, since: SHOT_RELEASE };
  let team: Team = SCRIPT[0].team;
  let since = 0;
  for (const s of SCRIPT) {
    if (s.t > t) break;
    if (s.team !== team) {
      team = s.team;
      // a restart is not a transition: since = 0 marks settled possession
      since = s === RESTART_TOUCH ? 0 : s.t;
    }
  }
  return { team, since };
}

export function generateLiveMatch(opts: { formation?: FormationName; awayFormation?: FormationName; fps?: number; seed?: number } = {}): {
  tracks: TrackRow[];
  frames: FrameMetaRow[];
  durationSec: number;
  periods: Array<{ period: number; start_sec: number; end_sec: number; home_attack_direction: 'ltr' | 'rtl' }>;
} {
  const fps = opts.fps ?? 10;
  const durationSec = 60;
  const rnd = rng32(opts.seed ?? 7);
  const tpl: Record<Team, Array<[string, number, number]>> = {
    home: FORMATIONS[opts.formation ?? '4-4-2'],
    away: FORMATIONS[opts.awayFormation ?? '4-3-3'],
  };
  const phase0: Record<Team, number[]> = { home: [], away: [] };
  const pos: Record<Team, Array<[number, number]>> = {
    home: tpl.home.map(([, x, y]) => [x + 10, y]),
    away: tpl.away.map(([, x, y]) => [x - 4, y]),
  };
  for (const tm of ['home', 'away'] as Team[]) phase0[tm] = tpl[tm].map(() => rnd() * Math.PI * 2);

  const toRaw = (tm: Team, x: number, y: number): [number, number] => (tm === 'home' ? [x, y] : [105 - x, 68 - y]);
  const toTeam = (tm: Team, x: number, y: number): [number, number] => (tm === 'home' ? [x, y] : [105 - x, 68 - y]);

  const tracks: TrackRow[] = [];
  const frames: FrameMetaRow[] = [];
  let ballRaw: [number, number] = toRaw('home', pos.home[2][0] + 0.6, pos.home[2][1]);
  let releaseRaw: [number, number] = ballRaw;
  let lastScriptIdx = -1;
  let restartSpot: [number, number] | null = null;
  const n = Math.round(durationSec * fps);

  for (let fi = 0; fi < n; fi++) {
    const t = Number((fi / fps).toFixed(3));
    const dt = 1 / fps;
    const own = ownerAt(t);
    const dead = t >= SHOT.t && t < RESTART_END;

    // ---- team targets ------------------------------------------------------------------------
    for (const tm of ['home', 'away'] as Team[]) {
      const has = own.team === tm;
      const sinceChange = t - own.since;
      const [bx, by] = toTeam(tm, ballRaw[0], ballRaw[1]);
      let shift = 0;
      let widthK = 1;
      let maxV = 3.0;
      let ySide = 0;
      if (dead) {
        shift = tm === SHOT.team ? 14 : -2;
        maxV = 2.0;
      } else if (has && sinceChange < 4.5 && own.since > 0) {
        shift = 22; // attacking transition: everyone sprints forward
        widthK = 0.95;
        maxV = 7.5;
      } else if (has) {
        shift = 14;
        widthK = 1.1;
      } else if (!has && own.team && sinceChange < 4.0 && own.since > 0) {
        shift = -10; // defensive transition: run back
        widthK = 0.85;
        maxV = 7.0;
      } else {
        // settled defending block, shifting to the ball side; press before the planned regain
        const pressing = tm === 'home' && t > 26.5 && t < 29.6;
        shift = pressing ? 12 : -3;
        widthK = 0.78;
        ySide = 0.3 * (by - 34);
        maxV = pressing ? 6.0 : 3.0;
      }
      tpl[tm].forEach(([role, x0, y0], i) => {
        const isGk = role === 'GK';
        let tx = isGk ? Math.min(16, x0 + shift * 0.25) : x0 + shift;
        let ty = isGk ? 34 + 0.15 * (by - 34) : 34 + (y0 - 34) * widthK + ySide;
        // alive: slow individual wander
        if (!isGk) {
          tx += 1.4 * Math.sin(0.45 * t + phase0[tm][i]);
          ty += 1.2 * Math.cos(0.37 * t + phase0[tm][i] * 1.3);
        }
        // the nearest defender closes down the ball (stays ~4 m off, so the ball is not contested)
        if (!dead && !has && own.team && !isGk) {
          const d = Math.hypot(pos[tm][i][0] - bx, pos[tm][i][1] - by);
          const nearestD = Math.min(...pos[tm].map(([px, py], j) => (tpl[tm][j][0] === 'GK' ? Infinity : Math.hypot(px - bx, py - by))));
          if (d <= nearestD + 1e-6 && d < 18) {
            const k = Math.max(0, (d - 4.2) / d);
            tx = pos[tm][i][0] + (bx - pos[tm][i][0]) * k;
            ty = pos[tm][i][1] + (by - pos[tm][i][1]) * k;
          }
        }
        // everyone else keeps a few metres off the ball, so only the carrier controls it
        if (!dead && !has && own.team) {
          const d = Math.hypot(tx - bx, ty - by);
          if (d < 4.5) {
            const k = 4.5 / Math.max(d, 1e-3);
            tx = bx + (tx - bx) * k + (d < 1e-3 ? 4.5 : 0);
            ty = by + (ty - by) * k;
          }
        }
        tx = Math.max(1, Math.min(104, tx));
        ty = Math.max(1.5, Math.min(66.5, ty));
        const [cx, cy] = pos[tm][i];
        const dx = tx - cx;
        const dy = ty - cy;
        const d = Math.hypot(dx, dy);
        const step = Math.min(d, maxV * dt, d * 0.6 * dt * 4);
        if (d > 1e-6) pos[tm][i] = [cx + (dx / d) * step, cy + (dy / d) * step];
        if (!dead && !has && own.team) {
          const db = Math.hypot(pos[tm][i][0] - bx, pos[tm][i][1] - by);
          if (db < 3.4) {
            const k = 3.4 / Math.max(db, 1e-3);
            pos[tm][i] = [bx + (pos[tm][i][0] - bx) * k + (db < 1e-3 ? 3.4 : 0), by + (pos[tm][i][1] - by) * k];
          }
        }
      });
    }

    // ---- ball -------------------------------------------------------------------------------
    let k = -1;
    for (let j = 0; j < SCRIPT.length; j++) if (SCRIPT[j].t <= t + 1e-9) k = j;
    const next = SCRIPT[k + 1];
    const cur = k >= 0 ? SCRIPT[k] : null;
    const carrierRaw = (s: Touch): [number, number] => {
      const [px, py] = pos[s.team][s.idx];
      return toRaw(s.team, px + 0.6, py);
    };
    if (t >= SHOT_RELEASE && t < SHOT.t) {
      if (lastScriptIdx !== -2) {
        releaseRaw = ballRaw;
        lastScriptIdx = -2;
      }
      const a = (t - SHOT_RELEASE) / (SHOT.t - SHOT_RELEASE);
      const outRaw = toRaw(SHOT.team, SHOT.out[0], SHOT.out[1]);
      ballRaw = [releaseRaw[0] + (outRaw[0] - releaseRaw[0]) * a, releaseRaw[1] + (outRaw[1] - releaseRaw[1]) * a];
    } else if (t >= SHOT.t && t < SHOT.restartAt) {
      ballRaw = toRaw(SHOT.team, SHOT.out[0], SHOT.out[1]);
    } else if (t >= SHOT.restartAt && t <= RESTART_END) {
      // goal kick: the ball lies still at the six-yard box
      if (!restartSpot) restartSpot = toRaw(SHOT.restartTeam, 5.5, 26.0);
      ballRaw = restartSpot;
    } else if (next && t > next.t - (next.flight ?? 0.9)) {
      if (lastScriptIdx !== k) {
        releaseRaw = ballRaw;
        lastScriptIdx = k;
      }
      const f = next.flight ?? 0.9;
      const a = (t - (next.t - f)) / f;
      const tgt = carrierRaw(next);
      ballRaw = [releaseRaw[0] + (tgt[0] - releaseRaw[0]) * a, releaseRaw[1] + (tgt[1] - releaseRaw[1]) * a];
    } else if (cur) {
      ballRaw = carrierRaw(cur);
    }

    // ---- rows -------------------------------------------------------------------------------
    let visH = 0;
    let visA = 0;
    for (const tm of ['home', 'away'] as Team[]) {
      tpl[tm].forEach(([role], i) => {
        const [x, y] = toRaw(tm, pos[tm][i][0] + (rnd() - 0.5) * 0.3, pos[tm][i][1] + (rnd() - 0.5) * 0.3);
        const cls = role === 'GK' ? 'goalkeeper' : 'player';
        if (cls === 'player') tm === 'home' ? visH++ : visA++;
        tracks.push({
          t,
          period: 1,
          track_id: (tm === 'home' ? 100 : 200) + i,
          role_slot: -1,
          jersey_num: i + 1,
          cls,
          team: tm,
          x,
          y,
          px_x: x * 10,
          px_y: y * 10,
          conf: 0.95,
          interpolated: false,
          airborne_suspected: false,
        });
      });
    }
    tracks.push({
      t,
      period: 1,
      track_id: -1,
      role_slot: -1,
      jersey_num: -1,
      cls: 'ball',
      team: 'none',
      x: ballRaw[0],
      y: ballRaw[1],
      px_x: ballRaw[0] * 10,
      px_y: ballRaw[1] * 10,
      conf: 0.9,
      interpolated: false,
      airborne_suspected: false,
    });
    frames.push({ t, scene_cut: false, homography_quality: 0.95, H: [1, 0, 0, 0, 1, 0, 0, 0, 1], visible_home: visH, visible_away: visA });
  }
  return { tracks, frames, durationSec, periods: [{ period: 1, start_sec: 0, end_sec: durationSec, home_attack_direction: 'ltr' }] };
}
