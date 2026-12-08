/**
 * Sample broadcast match (about 95 minutes) for the broadcast UI without a server.
 *
 * Everything is a deterministic function of time, so any 5-minute chunk can be built on demand:
 * true positions of 22 players and the ball -> a TV camera that follows the ball (field-of-view trapezoid)
 * -> players inside the view are 'observed', the rest come from the same imputer the server uses.
 * Shots alternate between the main wide camera, close-ups, low angles and replays after events.
 */
import { FormationImputer, FORMATION_SLOTS, fromTeam, pointInPolygon, round2, toTeam } from './broadcastImpute';
import {
  BROADCAST_SCHEMA,
  type BroadcastChunk,
  type BroadcastEvent,
  type BroadcastFrame,
  type BroadcastMeta,
  type BroadcastPlayer,
  type BroadcastSource,
  type Pt,
  type ShotSegment,
  type ShotType,
} from './broadcastTypes';

const P1_END = 47 * 60; // first half incl. stoppage
const P2_START = P1_END + 20; // a short half-time graphic between the halves
const DURATION = 95 * 60;
const CHUNK_SEC = 300;
const FPS = 5;
const HOME_FORMATION = '4-3-3';
const AWAY_FORMATION = '4-2-3-1';

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
/** stable pseudo-random in [0,1) for an integer key */
const hash01 = (k: number) => mulberry32(k * 2654435761)();

const EVENTS: Array<BroadcastEvent & { side?: 'home' | 'away' }> = [
  { t: 0, label: '전반 시작', kind: 'period' },
  { t: 8 * 60 + 12, label: '우리팀 슈팅', kind: 'shot', side: 'home' },
  { t: 17 * 60 + 40, label: '상대팀 코너킥', kind: 'corner', side: 'away' },
  { t: 23 * 60 + 5, label: '골 · 우리팀 1-0', kind: 'goal', side: 'home' },
  { t: 38 * 60 + 50, label: '상대팀 슈팅', kind: 'shot', side: 'away' },
  { t: 44 * 60 + 10, label: '우리팀 프리킥', kind: 'freekick', side: 'home' },
  { t: P2_START, label: '후반 시작', kind: 'period' },
  { t: 51 * 60 + 30, label: '우리팀 슈팅', kind: 'shot', side: 'home' },
  { t: 58 * 60 + 22, label: '골 · 상대팀 1-1', kind: 'goal', side: 'away' },
  { t: 67 * 60 + 45, label: '교체', kind: 'sub' },
  { t: 74 * 60 + 10, label: '상대팀 슈팅', kind: 'shot', side: 'away' },
  { t: 81 * 60 + 33, label: '골 · 우리팀 2-1', kind: 'goal', side: 'home' },
  { t: 88 * 60 + 5, label: '우리팀 슈팅', kind: 'shot', side: 'home' },
  { t: 92 * 60 + 40, label: '상대팀 코너킥', kind: 'corner', side: 'away' },
];

// ---------- shot list ------------------------------------------------------------------------
export function buildMockSegments(): ShotSegment[] {
  const rnd = mulberry32(77);
  const segs: ShotSegment[] = [];
  const push = (start: number, end: number, shot_type: ShotType) => {
    if (end - start < 0.2) return;
    const last = segs[segs.length - 1];
    if (last && last.shot_type === shot_type && Math.abs(last.end - start) < 1e-6) last.end = end;
    else segs.push({ start: round1(start), end: round1(end), shot_type });
  };
  const cuts = EVENTS.filter((e) => e.kind !== 'period' && e.kind !== 'sub');
  let t = 0;
  let ei = 0;
  while (t < DURATION) {
    if (t >= P1_END && t < P2_START) {
      push(t, P2_START, 'OTHER');
      t = P2_START;
      continue;
    }
    const halfEnd = t < P1_END ? P1_END : DURATION;
    let wide = 8 + rnd() * 32;
    const ev = cuts[ei];
    if (ev && ev.t >= t && ev.t < t + wide + 2) {
      // the director stays wide until just after the event, then cuts to close-up and replay
      const end = Math.min(halfEnd, ev.t + 2.5);
      push(t, end, 'MAIN_WIDE');
      t = end;
      const goal = ev.kind === 'goal';
      const cu = goal ? 12 : 4 + rnd() * 3;
      const rp = goal ? 18 : 7 + rnd() * 5;
      push(t, Math.min(halfEnd, t + cu), 'CLOSEUP');
      t = Math.min(halfEnd, t + cu);
      push(t, Math.min(halfEnd, t + rp), 'REPLAY');
      t = Math.min(halfEnd, t + rp);
      ei++;
      continue;
    }
    while (cuts[ei] && cuts[ei].t < t) ei++;
    const end = Math.min(halfEnd, t + wide);
    push(t, end, 'MAIN_WIDE');
    t = end;
    if (t >= halfEnd) continue;
    const r = rnd();
    if (r < 0.55) {
      const d = 3 + rnd() * 5;
      push(t, Math.min(halfEnd, t + d), 'CLOSEUP');
      t = Math.min(halfEnd, t + d);
    } else if (r < 0.72) {
      const d = 2 + rnd() * 3;
      push(t, Math.min(halfEnd, t + d), 'LOW_ANGLE');
      t = Math.min(halfEnd, t + d);
    }
  }
  return segs;
}
const round1 = (v: number) => Math.round(v * 10) / 10;

// ---------- ground truth ---------------------------------------------------------------------
const period = (t: number) => (t < P2_START ? 1 : 2);
/** home attacks left-to-right in the first half */
const homeLtr = (t: number) => period(t) === 1;

export function trueBall(t: number): Pt {
  const x = 52.5 + 30 * Math.sin(t / 23 + 0.7) + 12 * Math.sin(t / 7.3 + 1.9) + 4 * Math.sin(t / 2.9);
  const y = 34 + 20 * Math.sin(t / 17 + 0.3) * Math.cos(t / 41) + 6 * Math.sin(t / 5.1 + 2.2);
  return [Math.max(1, Math.min(104, x)), Math.max(1, Math.min(67, y))];
}

/** smooth possession: +1 home, -1 away */
function possession(t: number): number {
  return Math.tanh(3 * Math.sin(t / 19 + 0.6 * Math.sin(t / 7)));
}

export function truePlayer(team: 'home' | 'away', slot: number, t: number): Pt {
  const ltr = team === 'home' ? homeLtr(t) : !homeLtr(t);
  const tmpl = FORMATION_SLOTS[team === 'home' ? HOME_FORMATION : AWAY_FORMATION];
  const ballT = toTeam(trueBall(t), ltr);
  const poss = team === 'home' ? possession(t) : -possession(t); // +1 in possession
  const k = 0.5 + 0.5 * poss; // 0 out .. 1 in possession
  let u: number;
  let v: number;
  if (slot === 0) {
    u = 4 + 0.1 * ballT[0];
    v = 34 + 0.18 * (ballT[1] - 34);
  } else {
    const [, au, av] = tmpl[slot];
    const cu = 0.55 * ballT[0] + 14 + (k * 10 - 4);
    const cv = 34 + 0.35 * (ballT[1] - 34);
    const ku = 0.8 + 0.25 * k;
    const kv = 0.75 + 0.35 * k;
    const seed = (team === 'home' ? 11 : 37) + slot * 7;
    u = cu + ku * (au - 44) + 2.5 * Math.sin(t / (3 + (seed % 5)) + seed);
    v = cv + kv * (av - 34) + 2.2 * Math.sin(t / (4 + (seed % 3)) + seed * 1.3);
  }
  const p = fromTeam([u, v], ltr);
  return [Math.max(0.5, Math.min(104.5, p[0])), Math.max(0.5, Math.min(67.5, p[1]))];
}

/** The main camera sits at the near touchline (y=68) and follows the ball with a little lag. */
export function mockFov(t: number): Pt[] {
  const cx = trueBall(t - 1.2)[0];
  const halfFar = 25 + 7 * Math.sin(t / 37);
  const halfNear = halfFar * 0.58;
  const nearY = Math.min(68, 61 + 7 * Math.abs(Math.sin(t / 29)));
  const cl = (x: number) => Math.max(0, Math.min(105, x));
  return [
    [cl(cx - halfFar), 0],
    [cl(cx + halfFar), 0],
    [cl(cx + halfNear), nearY],
    [cl(cx - halfNear), nearY],
  ];
}

// ---------- chunks ---------------------------------------------------------------------------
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

function buildFrame(t: number, segs: ShotSegment[], imputer: FormationImputer): BroadcastFrame {
  const seg = segmentAt(segs, t);
  const shot: ShotType = seg?.shot_type ?? 'MAIN_WIDE';
  const per = period(t);
  if (shot !== 'MAIN_WIDE') {
    return { t: round2(t), period: per, shot_type: shot, homography_confidence: 0, fov_polygon: null, ball: null, players: [] };
  }
  const fov = mockFov(t);
  const frameKey = Math.round(t * FPS);
  const noise = (k: number) => (hash01(frameKey * 131 + k) - 0.5) * 0.7;
  const ballTrue = trueBall(t);
  const ballSeen = pointInPolygon(ballTrue, fov) && hash01(frameKey * 7 + 3) > 0.12;
  const ball = ballSeen
    ? { x: round2(ballTrue[0] + noise(1) * 0.3), y: round2(ballTrue[1] + noise(2) * 0.3), status: 'observed' as const, confidence: round2(0.7 + 0.25 * hash01(frameKey + 5)) }
    : { x: round2(ballTrue[0]), y: round2(ballTrue[1]), status: 'inferred' as const, confidence: 0.35 };
  const players: BroadcastPlayer[] = [];
  for (const team of ['home', 'away'] as const) {
    const observed: BroadcastPlayer[] = [];
    const tmpl = FORMATION_SLOTS[team === 'home' ? HOME_FORMATION : AWAY_FORMATION];
    for (let s = 0; s < 11; s++) {
      const p = truePlayer(team, s, t);
      const key = (team === 'home' ? 0 : 50) + s;
      if (!pointInPolygon(p, fov) || hash01(frameKey * 97 + key) < 0.04) continue; // off screen or occluded
      observed.push({
        id: (team === 'home' ? 100 : 200) + s,
        team,
        role: s === 0 ? 'GK' : 'PLAYER',
        // re-ID across shots is not perfect: a third of the players come in without a known slot
        slot: hash01(key * 13 + Math.floor(t / 30)) < 0.33 ? -1 : s,
        position: tmpl[s][0],
        jersey: -1,
        x: round2(p[0] + noise(key)),
        y: round2(p[1] + noise(key + 100)),
        status: 'observed',
        confidence: round2(0.78 + 0.19 * hash01(frameKey * 3 + key)),
      });
    }
    const inferred = imputer.impute({
      t,
      team,
      formation: team === 'home' ? HOME_FORMATION : AWAY_FORMATION,
      attacksLtr: team === 'home' ? homeLtr(t) : !homeLtr(t),
      observed,
      ball: [ball.x, ball.y],
      fov,
    });
    // observed players whose slot was matched get the id of that slot (stable ids for the board)
    for (const o of observed) if ((o.slot ?? -1) >= 0) o.id = (team === 'home' ? 100 : 200) + (o.slot as number);
    players.push(...observed, ...inferred);
  }
  const hc = 0.72 + 0.2 * Math.sin(t / 13) * Math.sin(t / 5.3);
  return { t: round2(t), period: per, shot_type: 'MAIN_WIDE', homography_confidence: round2(hc), fov_polygon: fov.map(([x, y]) => [round2(x), round2(y)] as Pt), ball, players };
}

export function buildMockChunk(idx: number, segs = buildMockSegments()): BroadcastChunk {
  const t0 = idx * CHUNK_SEC;
  const t1 = Math.min(DURATION, t0 + CHUNK_SEC);
  const imputer = new FormationImputer();
  // warm the last-seen memory with the 30 s before the chunk, so chunks do not depend on each other
  for (let t = Math.max(0, t0 - 30); t < t0; t += 1 / FPS) {
    if (segmentAt(segs, t)?.shot_type === 'MAIN_WIDE') buildFrame(t, segs, imputer);
  }
  const frames: BroadcastFrame[] = [];
  const n = Math.round((t1 - t0) * FPS);
  for (let i = 0; i < n; i++) frames.push(buildFrame(t0 + i / FPS, segs, imputer));
  return { schema: BROADCAST_SCHEMA, chunk_idx: idx, t_start: t0, t_end: t1, frames };
}

export function buildMockMeta(): BroadcastMeta {
  const segs = buildMockSegments();
  const nonTactical = segs.filter((s) => s.shot_type !== 'MAIN_WIDE');
  const wideSec = segs.filter((s) => s.shot_type === 'MAIN_WIDE').reduce((a, s) => a + (s.end - s.start), 0);
  // share of players the camera shows, sampled every 10 s of tactical footage
  let seen = 0;
  let total = 0;
  for (let t = 0; t < DURATION; t += 10) {
    if (segmentAt(segs, t)?.shot_type !== 'MAIN_WIDE') continue;
    const fov = mockFov(t);
    for (const team of ['home', 'away'] as const) for (let s = 0; s < 11; s++) seen += pointInPolygon(truePlayer(team, s, t), fov) ? 1 : 0;
    total += 22;
  }
  return {
    schema: BROADCAST_SCHEMA,
    job_id: 'sample-broadcast',
    mode: 'broadcast_90m',
    title: '중계화면 예시 경기 (가상 데이터)',
    duration_sec: DURATION,
    sample_fps: FPS,
    chunk_sec: CHUNK_SEC,
    n_chunks: Math.ceil(DURATION / CHUNK_SEC),
    chunks_ready: Math.ceil(DURATION / CHUNK_SEC),
    periods: [
      { period: 1, start: 0, end: P1_END, home_attack_direction: 'ltr' },
      { period: 2, start: P2_START, end: DURATION, home_attack_direction: 'rtl' },
    ],
    segments: segs,
    non_tactical_segments: nonTactical,
    teams: {
      home: { name: '우리팀', color: '#22e1ff', formation: HOME_FORMATION },
      away: { name: '상대팀', color: '#ff5d8f', formation: AWAY_FORMATION },
    },
    events: EVENTS.map(({ t, label, kind }) => ({ t, label, kind })),
    summary: { main_wide_ratio: round2(wideSec / DURATION), observed_ratio: round2(seen / Math.max(1, total)), mean_homography_confidence: 0.72, imputer: 'formation-block-v1' },
  };
}

/** In-browser source: chunks are built on demand (a few tens of ms each). */
export function mockBroadcastSource(): BroadcastSource {
  const segs = buildMockSegments();
  const cache = new Map<number, BroadcastChunk>();
  return {
    kind: 'mock',
    getMeta: async () => buildMockMeta(),
    getChunk: async (idx) => {
      let c = cache.get(idx);
      if (!c) {
        c = buildMockChunk(idx, segs);
        cache.set(idx, c);
      }
      return c;
    },
  };
}
