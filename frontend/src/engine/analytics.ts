/**
 * Pure TypeScript Analytics Engine for standalone browser execution (SPEC 5, 6.2, 8.2, 8.3).
 * Ports FCY assignRoles / splitLines and TactiX Studio Python analytics 1:1.
 */
import { getPositionKo } from '../data/positions';
import { buildInsights } from './insights';
import { computeV3Blocks } from './phases';
import type { TrackRow } from '../store/projectStore';
import type { FrameMetaRow } from './homography';

const PITCH_L = 105.0;
const PITCH_W = 68.0;
const MIN_HQ = 0.6;
const MIN_VIS = 6;
const CONTROL_R = 2.5;
const CONFIRM_SEC = 0.5;
const HOLD_SEC = 2.0;
const MISSING_DEAD_SEC = 1.0;
const MIN_SAMPLE_SEC = 5.0;

function hungarian(cost: number[][]): number[] {
  const n = cost.length;
  const u = new Float64Array(n + 1);
  const v = new Float64Array(n + 1);
  const p = new Int32Array(n + 1);
  const way = new Int32Array(n + 1);

  for (let i = 1; i <= n; i++) {
    p[0] = i;
    let j0 = 0;
    const minv = new Float64Array(n + 1).fill(Infinity);
    const used = new Uint8Array(n + 1);
    do {
      used[j0] = 1;
      const i0 = p[j0];
      let delta = Infinity;
      let j1 = 0;
      for (let j = 1; j <= n; j++) {
        if (used[j]) continue;
        const cur = cost[i0 - 1][j - 1] - u[i0] - v[j];
        if (cur < minv[j]) {
          minv[j] = cur;
          way[j] = j0;
        }
        if (minv[j] < delta) {
          delta = minv[j];
          j1 = j;
        }
      }
      for (let j = 0; j <= n; j++) {
        if (used[j]) {
          u[p[j]] += delta;
          v[j] -= delta;
        } else {
          minv[j] -= delta;
        }
      }
      j0 = j1;
    } while (p[j0] !== 0);
    do {
      const j1 = way[j0];
      p[j0] = p[j1];
      j0 = j1;
    } while (j0);
  }
  const ans = new Array<number>(n).fill(0);
  for (let j = 1; j <= n; j++) ans[p[j] - 1] = j - 1;
  return ans;
}

export function splitLinesDP(xsSorted: number[], numLines: number): { sizes: number[]; cost: number } {
  const n = xsSorted.length;
  if (numLines <= 0 || n < numLines) {
    return { sizes: n > 0 ? [n] : [], cost: 0 };
  }
  const ps = new Float64Array(n + 1);
  const ps2 = new Float64Array(n + 1);
  for (let i = 0; i < n; i++) {
    ps[i + 1] = ps[i] + xsSorted[i];
    ps2[i + 1] = ps2[i] + xsSorted[i] * xsSorted[i];
  }
  const sse = (a: number, b: number) => {
    const cnt = b - a;
    const s = ps[b] - ps[a];
    const q = ps2[b] - ps2[a];
    return q - (s * s) / cnt;
  };
  const dp = Array.from({ length: numLines + 1 }, () => new Float64Array(n + 1).fill(Infinity));
  const cut = Array.from({ length: numLines + 1 }, () => new Int32Array(n + 1));
  dp[0][0] = 0;

  for (let l = 1; l <= numLines; l++) {
    for (let j = l; j <= n; j++) {
      for (let i = l - 1; i < j; i++) {
        const c = dp[l - 1][i] + sse(i, j);
        if (c < dp[l][j]) {
          dp[l][j] = c;
          cut[l][j] = i;
        }
      }
    }
  }
  const sizes: number[] = [];
  let j = n;
  for (let l = numLines; l >= 1; l--) {
    const prev = cut[l][j];
    sizes.unshift(j - prev);
    j = prev;
  }
  return { sizes, cost: dp[numLines][n] };
}

export function classifyFormation(slotCoords: Array<[number, number]>, sampleSec?: number) {
  if (sampleSec !== undefined && sampleSec < MIN_SAMPLE_SEC) {
    return { string: null, lines: null, confidence: null, reason: `Low sample (${sampleSec.toFixed(1)}s < ${MIN_SAMPLE_SEC}s)` };
  }
  const n = slotCoords.length;
  if (n < 8) {
    return { string: null, lines: null, confidence: null, reason: `Insufficient slots (${n} < 8)` };
  }
  const order = slotCoords.map((_, i) => i).sort((a, b) => slotCoords[a][0] - slotCoords[b][0]);
  const xsSorted = order.map((i) => slotCoords[i][0]);
  const s3 = splitLinesDP(xsSorted, 3);
  let chosen = s3;
  const s4 = splitLinesDP(xsSorted, 4);
  if (s3.cost / n > 6.0 && s4.cost < s3.cost * 0.4) {
    chosen = s4;
  }
  const groups: number[][] = [];
  let at = 0;
  for (const sz of chosen.sizes) {
    groups.push(order.slice(at, at + sz).sort((a, b) => slotCoords[a][1] - slotCoords[b][1]));
    at += sz;
  }
  const means = groups.map((g) => g.reduce((s, i) => s + slotCoords[i][0], 0) / g.length);
  const stds = groups.map((g) => {
    if (g.length <= 1) return 0.5;
    const m = g.reduce((s, i) => s + slotCoords[i][0], 0) / g.length;
    return Math.sqrt(g.reduce((s, i) => s + (slotCoords[i][0] - m) ** 2, 0) / g.length);
  });
  let minGap = Infinity;
  for (let i = 1; i < means.length; i++) minGap = Math.min(minGap, means[i] - means[i - 1]);
  const meanStd = Math.max(1.0, stds.reduce((s, v) => s + v, 0) / stds.length);
  const conf = Math.max(0, Math.min(1, minGap / (meanStd * 4.0)));
  return { string: chosen.sizes.join('-'), lines: chosen.sizes.length, confidence: Number(conf.toFixed(4)) };
}

function labelLine(lineIdx: number[], coords: Array<[number, number]>, kind: string): string[] {
  const n = lineIdx.length;
  const ys = lineIdx.map((i) => coords[i][1]);
  const lw = n > 0 && ys[0] < 13.84;
  const rw = n > 0 && ys[ys.length - 1] >= 54.16;

  const tables: Record<string, Record<number, string[]>> = {
    DEF: {
      1: ['CB'],
      2: lw && rw ? ['LB', 'RB'] : ['LCB', 'RCB'],
      3: lw && rw ? ['LB', 'CB', 'RB'] : ['LCB', 'CB', 'RCB'],
      4: ['LB', 'LCB', 'RCB', 'RB'],
      5: ['LWB', 'LCB', 'CB', 'RCB', 'RWB'],
    },
    DM: {
      1: ['DM'],
      2: ['LDM', 'RDM'],
      3: ['LDM', 'DM', 'RDM'],
      4: ['LM', 'LDM', 'RDM', 'RM'],
      5: ['LM', 'LDM', 'DM', 'RDM', 'RM'],
    },
    AM: {
      1: ['CAM'],
      2: ['LAM', 'RAM'],
      3: ['LAM', 'CAM', 'RAM'],
      4: lw && rw ? ['LW', 'LAM', 'RAM', 'RW'] : ['LAM', 'LCM', 'RCM', 'RAM'],
      5: ['LM', 'LAM', 'CAM', 'RAM', 'RM'],
    },
    MID: {
      1: ['CM'],
      2: lw && rw ? ['LM', 'RM'] : ['LCM', 'RCM'],
      3: lw && rw ? ['LM', 'CM', 'RM'] : ['LCM', 'CM', 'RCM'],
      4: ['LM', 'LCM', 'RCM', 'RM'],
      5: ['LM', 'LCM', 'CM', 'RCM', 'RM'],
    },
    FWD: {
      1: ['ST'],
      2: lw && rw ? ['LW', 'RW'] : ['LST', 'RST'],
      3: ['LW', 'ST', 'RW'],
      4: ['LW', 'LST', 'RST', 'RW'],
      5: ['LW', 'LST', 'ST', 'RST', 'RW'],
    },
  };
  const tbl = tables[kind] ?? tables.MID;
  if (tbl[n]) return tbl[n];
  const base = tbl[5];
  return Array.from({ length: n }, (_, i) => base[Math.min(base.length - 1, Math.floor((i * base.length) / n))]);
}

function assignRolesFCY(framePts: Array<Array<[number, number]>>, maxK = 10) {
  const N = framePts.length;
  const counts = framePts.map((p) => p.length);
  const nz = counts.filter((c) => c > 0).sort((a, b) => a - b);
  if (!nz.length) return null;
  let K = Math.max(1, Math.min(maxK, Math.round(nz[Math.min(nz.length - 1, Math.floor(0.8 * nz.length))])));

  const exact: number[] = [];
  counts.forEach((c, i) => {
    if (c === K) exact.push(i);
  });
  let init = exact.length ? exact[exact.length >> 1] : -1;
  if (init < 0) {
    let best = Infinity;
    counts.forEach((c, i) => {
      if (c > K && c < best) {
        best = c;
        init = i;
      }
    });
  }
  if (init < 0) {
    init = counts.indexOf(Math.max(...counts));
    K = Math.min(K, counts[init]);
  }
  if (K <= 0) return null;

  const p0 = framePts[init].slice(0, K);
  const c0x = p0.reduce((s, p) => s + p[0], 0) / K;
  const c0y = p0.reduce((s, p) => s + p[1], 0) / K;
  let means: Array<[number, number]> = p0.map(([x, y]) => [x - c0x, y - c0y]);
  const offsets: Array<[number, number] | null> = framePts.map((pts) =>
    pts.length ? [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length] : null,
  );
  const assign = framePts.map((pts) => new Int32Array(pts.length).fill(-1));
  const GATE = 28 * 28;

  for (let it = 0; it < 10; it++) {
    const sx = new Float64Array(K);
    const sy = new Float64Array(K);
    const cn = new Float64Array(K);
    for (let i = 0; i < N; i++) {
      const P = framePts[i];
      const o = offsets[i];
      const n = P.length;
      if (!n || !o) continue;
      const size = Math.max(n, K);
      const cost: number[][] = Array.from({ length: size }, (_, r) =>
        Array.from({ length: size }, (_, c) => {
          if (r < n && c < K) {
            const dx = P[r][0] - o[0] - means[c][0];
            const dy = P[r][1] - o[1] - means[c][1];
            return Math.min(GATE, dx * dx + dy * dy);
          }
          return GATE;
        }),
      );
      const as = hungarian(cost);
      let ox = 0;
      let oy = 0;
      let m = 0;
      for (let r = 0; r < n; r++) {
        const c = as[r];
        assign[i][r] = c < K && cost[r][c] < GATE ? c : -1;
        if (assign[i][r] >= 0) {
          ox += P[r][0] - means[c][0];
          oy += P[r][1] - means[c][1];
          m++;
        }
      }
      if (m >= 2) offsets[i] = [ox / m, oy / m];
      const curO = offsets[i]!;
      for (let r = 0; r < n; r++) {
        const c = assign[i][r];
        if (c >= 0) {
          sx[c] += P[r][0] - curO[0];
          sy[c] += P[r][1] - curO[1];
          cn[c]++;
        }
      }
    }
    means = means.map((m, k) => (cn[k] > 0 ? [sx[k] / cn[k], sy[k] / cn[k]] : m));
    const mx = means.reduce((s, m) => s + m[0], 0) / K;
    const my = means.reduce((s, m) => s + m[1], 0) / K;
    means = means.map(([x, y]) => [x - mx, y - my]);
  }

  const valid = new Uint8Array(N);
  const rate = new Float64Array(K);
  const minV = Math.min(3, K);
  for (let i = 0; i < N; i++) {
    let m = 0;
    for (let r = 0; r < assign[i].length; r++) {
      const c = assign[i][r];
      if (c >= 0) {
        rate[c]++;
        m++;
      }
    }
    valid[i] = m >= minV ? 1 : 0;
  }
  const nValid = valid.reduce((a, b) => a + b, 0);
  for (let k = 0; k < K; k++) rate[k] /= Math.max(1, nValid);

  return { K, means, offsets, valid, assign, rate, nValid };
}

function emptyZoneBlock(reason?: string) {
  const thirds = {
    defensive: { sec: 0, pct: 0 },
    middle: { sec: 0, pct: 0 },
    attacking: { sec: 0, pct: 0 },
  };
  const lanes = {
    left: { sec: 0, pct: 0 },
    half_left: { sec: 0, pct: 0 },
    center: { sec: 0, pct: 0 },
    half_right: { sec: 0, pct: 0 },
    right: { sec: 0, pct: 0 },
  };
  const zones18: Record<string, { sec: number; pct: number }> = {};
  for (let i = 1; i <= 18; i++) zones18[String(i)] = { sec: 0, pct: 0 };
  return { thirds, lanes, zones18, total_sec: 0, ...(reason ? { reason } : {}) };
}

export function computeTacticalMetrics(
  rawTracks: TrackRow[],
  rawFrames: FrameMetaRow[],
  projectState: any = {},
): { metrics: any; enrichedTracks: TrackRow[] } {
  const ps = projectState || {};
  const lengthM = Number(ps.pitch?.length_m ?? PITCH_L);
  const widthM = Number(ps.pitch?.width_m ?? PITCH_W);

  // 1. Apply id_merges + pitch normalization
  const mergeMap = new Map<number, number>();
  for (const m of ps.id_merges ?? []) {
    const into = Number(m.into);
    for (const frm of m.from ?? []) mergeMap.set(Number(frm), into);
  }
  const tracks: TrackRow[] = rawTracks.map((r) => {
    let tid = r.track_id;
    const seen = new Set<number>();
    while (mergeMap.has(tid) && !seen.has(tid)) {
      seen.add(tid);
      tid = mergeMap.get(tid)!;
    }
    return {
      ...r,
      track_id: tid,
      x: (r.x * PITCH_L) / lengthM,
      y: (r.y * PITCH_W) / widthM,
    };
  });

  // 2. Infer attack direction per period
  const homeDirs = new Map<number, 'ltr' | 'rtl'>();
  for (const p of ps.periods ?? []) {
    if (p.home_attack_direction === 'ltr' || p.home_attack_direction === 'rtl') {
      homeDirs.set(Number(p.period), p.home_attack_direction);
    }
  }
  const periodsSet = new Set<number>(tracks.map((r) => r.period));
  if (!periodsSet.size) periodsSet.add(1);
  for (const per of periodsSet) {
    if (homeDirs.has(per)) continue;
    const gks = tracks.filter((r) => r.period === per && r.team === 'home' && r.cls === 'goalkeeper');
    if (gks.length) {
      const avgX = gks.reduce((s, r) => s + r.x, 0) / gks.length;
      homeDirs.set(per, avgX < PITCH_L / 2 ? 'ltr' : 'rtl');
    } else {
      homeDirs.set(per, 'ltr');
    }
  }

  // 3. Frame metadata & dt
  const sortedFrames = [...rawFrames].sort((a, b) => a.t - b.t);
  const nF = sortedFrames.length;
  const dts = new Float64Array(nF);
  if (nF >= 2) {
    const posDiffs: number[] = [];
    for (let i = 0; i < nF - 1; i++) {
      const d = sortedFrames[i + 1].t - sortedFrames[i].t;
      if (d > 0) posDiffs.push(d);
    }
    posDiffs.sort((a, b) => a - b);
    const medDt = posDiffs.length ? posDiffs[posDiffs.length >> 1] : 0.1;
    for (let i = 0; i < nF - 1; i++) {
      const d = sortedFrames[i + 1].t - sortedFrames[i].t;
      dts[i] = d > 0 ? d : medDt;
    }
    dts[nF - 1] = medDt;
  } else if (nF === 1) {
    dts[0] = 0.1;
  }

  // Index tracks by timestamp
  const tracksByT = new Map<number, TrackRow[]>();
  for (const r of tracks) {
    let arr = tracksByT.get(r.t);
    if (!arr) {
      arr = [];
      tracksByT.set(r.t, arr);
    }
    arr.push(r);
  }

  // 4. Possession state machine + valid frame masks
  let confirmedOwner: 'home' | 'away' | null = null;
  let candTeam: 'home' | 'away' | null = null;
  let candElapsed = 0;
  let sinceTouch = 0;
  let ballMissingElapsed = 0;

  const states: string[] = [];
  const validHomeTs = new Set<number>();
  const validAwayTs = new Set<number>();
  let anyValidCount = 0;
  let hqSum = 0;
  let ballDetCount = 0;
  const possSec = { home_sec: 0, away_sec: 0, contested_sec: 0, loose_sec: 0, dead_sec: 0 };

  for (let i = 0; i < nF; i++) {
    const fm = sortedFrames[i];
    const dt = dts[i];
    const fRows = tracksByT.get(fm.t) ?? [];
    const visH = fRows.filter((r) => r.team === 'home' && r.cls === 'player').length;
    const visA = fRows.filter((r) => r.team === 'away' && r.cls === 'player').length;
    const baseOk = !fm.scene_cut && fm.homography_quality >= MIN_HQ;
    const vH = baseOk && visH >= MIN_VIS;
    const vA = baseOk && visA >= MIN_VIS;
    if (vH) validHomeTs.add(fm.t);
    if (vA) validAwayTs.add(fm.t);
    if (vH || vA) anyValidCount++;
    hqSum += fm.homography_quality;

    const ball = fRows.find((r) => r.cls === 'ball');
    if (ball) ballDetCount++;

    let st = 'loose';
    if (fm.scene_cut) {
      confirmedOwner = null;
      candTeam = null;
      candElapsed = 0;
      sinceTouch = 0;
      ballMissingElapsed = 0;
      st = 'dead';
    } else if (!ball) {
      ballMissingElapsed += dt;
      sinceTouch += dt;
      candTeam = null;
      candElapsed = 0;
      if (ballMissingElapsed > MISSING_DEAD_SEC) {
        confirmedOwner = null;
        st = 'dead';
      } else if (confirmedOwner && sinceTouch <= HOLD_SEC) {
        st = confirmedOwner;
      } else {
        confirmedOwner = null;
        st = 'loose';
      }
    } else {
      ballMissingElapsed = 0;
      let dh = Infinity;
      let da = Infinity;
      for (const r of fRows) {
        if (r.cls !== 'player' && r.cls !== 'goalkeeper') continue;
        const dist = Math.hypot(r.x - ball.x, r.y - ball.y);
        if (r.team === 'home' && dist < dh) dh = dist;
        if (r.team === 'away' && dist < da) da = dist;
      }
      const hIn = dh <= CONTROL_R;
      const aIn = da <= CONTROL_R;
      if (hIn && aIn) {
        candTeam = null;
        candElapsed = 0;
        sinceTouch = 0;
        st = 'contested';
      } else if (hIn || aIn) {
        const tm: 'home' | 'away' = hIn ? 'home' : 'away';
        sinceTouch = 0;
        if (candTeam === tm) candElapsed += dt;
        else {
          candTeam = tm;
          candElapsed = dt;
        }
        if (confirmedOwner === tm) st = tm;
        else if (candElapsed >= CONFIRM_SEC - 1e-9) {
          confirmedOwner = tm;
          st = tm;
        } else if (confirmedOwner) {
          st = confirmedOwner;
        } else {
          st = 'loose';
        }
      } else {
        candTeam = null;
        candElapsed = 0;
        sinceTouch += dt;
        if (confirmedOwner && sinceTouch <= HOLD_SEC) st = confirmedOwner;
        else {
          confirmedOwner = null;
          st = 'loose';
        }
      }
    }
    states.push(st);
    (possSec as any)[`${st}_sec`] += dt;
  }

  const stateByT = new Map<number, string>();
  sortedFrames.forEach((fm, i) => stateByT.set(fm.t, states[i]));

  const toTeamXY = (x: number, y: number, period: number, team: 'home' | 'away'): [number, number] => {
    const hd = homeDirs.get(period) ?? 'ltr';
    const flip = (team === 'home' && hd === 'rtl') || (team === 'away' && hd === 'ltr');
    return flip ? [PITCH_L - x, PITCH_W - y] : [x, y];
  };

  // 5. Team analytics
  const teamsOut: Record<string, any> = {};
  for (const team of ['home', 'away'] as const) {
    const opp = team === 'home' ? 'away' : 'home';
    const validSet = team === 'home' ? validHomeTs : validAwayTs;
    const validFrames = sortedFrames.filter((f) => validSet.has(f.t));
    const useFrames = validFrames.length ? validFrames : sortedFrames;
    const useTs = useFrames.map((f) => f.t);

    const rosterMap = new Map<number, any>();
    for (const rEntry of ps.roster ?? []) {
      if (rEntry.team !== team) continue;
      for (const tid of rEntry.track_ids ?? []) rosterMap.set(Number(tid), rEntry);
    }

    const framePts: Array<Array<[number, number]>> = [];
    const metaRows: Array<Array<{ row: TrackRow; rx: number; ry: number }>> = [];
    for (const tVal of useTs) {
      const fRows = (tracksByT.get(tVal) ?? []).filter((r) => r.team === team && r.cls === 'player');
      const pts: Array<[number, number]> = [];
      const metas: Array<{ row: TrackRow; rx: number; ry: number }> = [];
      for (const r of fRows) {
        const [rx, ry] = toTeamXY(r.x, r.y, r.period, team);
        pts.push([rx, ry]);
        metas.push({ row: r, rx, ry });
      }
      framePts.push(pts);
      metaRows.push(metas);
    }

    const fcy = assignRolesFCY(framePts, 10);
    // Assign GK rows slot 0
    for (const r of tracks) {
      if (r.team === team && r.cls === 'goalkeeper') r.role_slot = 0;
    }

    let rolesOut: any[] = [];
    let playersOut: any[] = [];
    let groupsB2F: number[][] = [];
    let obsCoords: Array<[number, number]> = [];
    let inCoords: Array<[number, number]> = [];
    let outCoords: Array<[number, number]> = [];

    if (fcy) {
      const K = fcy.K;
      const validOffsets = fcy.offsets.filter((o, i) => fcy.valid[i] && o !== null) as Array<[number, number]>;
      const avgCx = validOffsets.length ? validOffsets.reduce((s, o) => s + o[0], 0) / validOffsets.length : PITCH_L / 2;
      const avgCy = validOffsets.length ? validOffsets.reduce((s, o) => s + o[1], 0) / validOffsets.length : PITCH_W / 2;

      const slotCoords: Array<[number, number]> = fcy.means.map(([mx, my]) => [
        Math.max(0.5, Math.min(PITCH_L - 0.5, mx + avgCx)),
        Math.max(0.5, Math.min(PITCH_W - 0.5, my + avgCy)),
      ]);

      // Label lines & slots
      const order = slotCoords.map((_, i) => i).sort((a, b) => slotCoords[a][0] - slotCoords[b][0]);
      const xsSorted = order.map((i) => slotCoords[i][0]);
      let sizes = [slotCoords.length];
      if (slotCoords.length > 3) {
        const s3 = splitLinesDP(xsSorted, 3);
        sizes = s3.sizes;
        if (slotCoords.length >= 8) {
          const s4 = splitLinesDP(xsSorted, 4);
          if (s3.cost / slotCoords.length > 6.0 && s4.cost < s3.cost * 0.4) sizes = s4.sizes;
        }
      }
      let at = 0;
      const rawGroups: number[][] = [];
      for (const sz of sizes) {
        rawGroups.push(order.slice(at, at + sz).sort((a, b) => slotCoords[a][1] - slotCoords[b][1]));
        at += sz;
      }
      const kinds =
        rawGroups.length === 1
          ? ['MID']
          : rawGroups.length === 2
          ? ['DEF', 'FWD']
          : rawGroups.length === 3
          ? ['DEF', 'MID', 'FWD']
          : ['DEF', 'DM', 'AM', 'FWD'];

      const posLabels = new Array<string>(K).fill('CM');
      const lineGroups = new Array<number>(K).fill(2);
      rawGroups.forEach((grp, idxB2F) => {
        const lg = rawGroups.length - idxB2F;
        const lbls = labelLine(grp, slotCoords, kinds[idxB2F]);
        grp.forEach((slotI, j) => {
          posLabels[slotI] = lbls[j];
          lineGroups[slotI] = lg;
        });
      });

      groupsB2F = rawGroups.map((g) => g.map((i) => i + 1));

      const slotInPts: Record<number, Array<[number, number]>> = {};
      const slotOutPts: Record<number, Array<[number, number]>> = {};
      const slotOcc: Record<number, Record<string, number>> = {};
      const pStats = new Map<string, any>();

      const getPStat = (pk: string, meta?: any) => {
        let psObj = pStats.get(pk);
        if (!psObj) {
          psObj = {
            player_key: pk,
            track_ids: new Set<number>(),
            jerseys: [] as number[],
            name: meta?.name ?? '',
            override: meta?.position_override ?? null,
            r_num: meta?.number ?? null,
            allPts: [] as Array<[number, number]>,
            inPts: [] as Array<[number, number]>,
            outPts: [] as Array<[number, number]>,
            slotCounts: {} as Record<number, number>,
            is_gk: false,
          };
          pStats.set(pk, psObj);
        }
        return psObj;
      };

      for (let i = 0; i < useTs.length; i++) {
        const st = stateByT.get(useTs[i]) ?? 'loose';
        const asg = fcy.assign[i];
        metaRows[i].forEach(({ row, rx, ry }, rIdx) => {
          const s0 = asg[rIdx];
          const slot = s0 >= 0 ? s0 + 1 : -1;
          row.role_slot = slot;
          const rm = rosterMap.get(row.track_id);
          const pk = rm?.player_key ?? `${team}#${row.track_id}`;
          const psObj = getPStat(pk, rm);
          psObj.track_ids.add(row.track_id);
          if (row.jersey_num > 0) psObj.jerseys.push(row.jersey_num);
          psObj.allPts.push([rx, ry]);
          if (st === team) psObj.inPts.push([rx, ry]);
          else if (st === opp) psObj.outPts.push([rx, ry]);
          if (slot > 0) {
            (slotInPts[slot] ??= []);
            (slotOutPts[slot] ??= []);
            if (st === team) slotInPts[slot].push([rx, ry]);
            else if (st === opp) slotOutPts[slot].push([rx, ry]);
            (slotOcc[slot] ??= {})[pk] = ((slotOcc[slot] ?? {})[pk] ?? 0) + 1;
            psObj.slotCounts[slot] = (psObj.slotCounts[slot] ?? 0) + 1;
          }
        });
      }

      // Register GK
      const gks = tracks.filter((r) => r.team === team && r.cls === 'goalkeeper');
      for (const gk of gks) {
        const [rx, ry] = toTeamXY(gk.x, gk.y, gk.period, team);
        const rm = rosterMap.get(gk.track_id);
        const pk = rm?.player_key ?? `${team}#${gk.track_id}`;
        const psObj = getPStat(pk, rm);
        psObj.is_gk = true;
        psObj.track_ids.add(gk.track_id);
        if (gk.jersey_num > 0) psObj.jerseys.push(gk.jersey_num);
        psObj.allPts.push([rx, ry]);
        psObj.slotCounts[0] = (psObj.slotCounts[0] ?? 0) + 1;
      }

      const slotToPos: Record<number, string> = { 0: 'GK' };
      const slotToLg: Record<number, number> = { 0: 0 };
      for (let k = 0; k < K; k++) {
        slotToPos[k + 1] = posLabels[k];
        slotToLg[k + 1] = lineGroups[k];
      }

      if (gks.length) {
        const gkPts = gks.map((g) => toTeamXY(g.x, g.y, g.period, team));
        const gx = gkPts.reduce((s, p) => s + p[0], 0) / gkPts.length;
        const gy = gkPts.reduce((s, p) => s + p[1], 0) / gkPts.length;
        rolesOut.push({
          slot: 0,
          position: 'GK',
          position_ko: getPositionKo('GK'),
          line_group: 0,
          avg_x: Number(gx.toFixed(3)),
          avg_y: Number(gy.toFixed(3)),
          in_poss: { x: Number(gx.toFixed(3)), y: Number(gy.toFixed(3)) },
          out_poss: { x: Number(gx.toFixed(3)), y: Number(gy.toFixed(3)) },
          occupants: [],
          confidence: 1.0,
        });
      }

      const meanPair = (pts?: Array<[number, number]>) =>
        pts && pts.length
          ? {
              x: Number((pts.reduce((s, p) => s + p[0], 0) / pts.length).toFixed(3)),
              y: Number((pts.reduce((s, p) => s + p[1], 0) / pts.length).toFixed(3)),
            }
          : null;

      for (let k = 0; k < K; k++) {
        const slot = k + 1;
        const occ = slotOcc[slot] ?? {};
        const tot = Object.values(occ).reduce((s, v) => s + v, 0) || 1;
        const occupants = Object.entries(occ)
          .sort((a, b) => b[1] - a[1])
          .map(([player_key, cnt]) => ({ player_key, time_share: Number((cnt / tot).toFixed(3)) }));
        const inPt = meanPair(slotInPts[slot]);
        const outPt = meanPair(slotOutPts[slot]);
        if (fcy.rate[k] >= 0.3) {
          obsCoords.push(slotCoords[k]);
          if (inPt) inCoords.push([inPt.x, inPt.y]);
          if (outPt) outCoords.push([outPt.x, outPt.y]);
        }
        rolesOut.push({
          slot,
          position: posLabels[k],
          position_ko: getPositionKo(posLabels[k]),
          line_group: lineGroups[k],
          avg_x: Number(slotCoords[k][0].toFixed(3)),
          avg_y: Number(slotCoords[k][1].toFixed(3)),
          in_poss: inPt,
          out_poss: outPt,
          occupants,
          confidence: Number(Math.min(1, fcy.rate[k]).toFixed(3)),
        });
      }

      const nValFrames = Math.max(1, useTs.length);
      playersOut = Array.from(pStats.values())
        .sort((a, b) => b.allPts.length - a.allPts.length)
        .map((psObj) => {
          const avgX = psObj.allPts.reduce((s: number, p: [number, number]) => s + p[0], 0) / psObj.allPts.length;
          const avgY = psObj.allPts.reduce((s: number, p: [number, number]) => s + p[1], 0) / psObj.allPts.length;
          const inM = meanPair(psObj.inPts);
          const outM = meanPair(psObj.outPts);

          const posCounts: Record<string, number> = {};
          for (const [sStr, cnt] of Object.entries(psObj.slotCounts)) {
            const posName = slotToPos[Number(sStr)] ?? 'CM';
            posCounts[posName] = (posCounts[posName] ?? 0) + (cnt as number);
          }
          const totPos = Object.values(posCounts).reduce((s, v) => s + v, 0);
          const position_shares: Record<string, number> = {};
          if (totPos > 0) {
            Object.entries(posCounts)
              .sort((a, b) => b[1] - a[1])
              .forEach(([k, v]) => {
                position_shares[k] = Number((v / totPos).toFixed(3));
              });
          }

          let primary_position: string | null = null;
          let free_role = false;
          let line_group: number | null = null;
          if (psObj.override) {
            primary_position = psObj.override;
            line_group = rolesOut.find((r) => r.position === primary_position)?.line_group ?? 2;
          } else if (Object.keys(position_shares).length) {
            primary_position = Object.keys(position_shares)[0];
            free_role = position_shares[primary_position] < 0.5;
            const topSlot = Number(Object.entries(psObj.slotCounts).sort((a: any, b: any) => b[1] - a[1])[0][0]);
            line_group = slotToLg[topSlot] ?? 2;
          } else if (psObj.is_gk) {
            primary_position = 'GK';
            line_group = 0;
          }

          let jersey_num: number | null = psObj.r_num;
          let jersey_conf: number | null = jersey_num !== null ? 1.0 : null;
          if (jersey_num === null && psObj.jerseys.length) {
            const countsMap = new Map<number, number>();
            psObj.jerseys.forEach((j: number) => countsMap.set(j, (countsMap.get(j) ?? 0) + 1));
            const best = Array.from(countsMap.entries()).sort((a, b) => b[1] - a[1])[0];
            jersey_num = best[0];
            jersey_conf = Number((best[1] / psObj.jerseys.length).toFixed(3));
          }
          const label = `${jersey_num !== null ? `#${jersey_num} ` : ''}${primary_position ?? ''}${psObj.name ? ` ${psObj.name}` : ''}`.trim();
          return {
            player_key: psObj.player_key,
            track_ids: Array.from(psObj.track_ids).sort((a: any, b: any) => a - b),
            jersey_num,
            jersey_conf,
            label,
            name: psObj.name,
            primary_position,
            free_role,
            position_shares,
            line_group,
            avg_x: Number(avgX.toFixed(3)),
            avg_y: Number(avgY.toFixed(3)),
            in_poss_x: inM?.x ?? null,
            in_poss_y: inM?.y ?? null,
            out_poss_x: outM?.x ?? null,
            out_poss_y: outM?.y ?? null,
            visible_ratio: Number(Math.min(1, psObj.allPts.length / nValFrames).toFixed(3)),
          };
        });
    }

    const inSec = sortedFrames.reduce((s, f, i) => (states[i] === team ? s + dts[i] : s), 0);
    const outSec = sortedFrames.reduce((s, f, i) => (states[i] === opp ? s + dts[i] : s), 0);
    const valSec = sortedFrames.reduce((s, f, i) => (validSet.has(f.t) ? s + dts[i] : s), 0);

    // Spacing per phase
    const groupsF2B = [...groupsB2F].reverse();
    const slotToLine = new Map<number, number>();
    groupsF2B.forEach((g, lIdx) => g.forEach((s) => slotToLine.set(s, lIdx)));
    const defLineIdx = Math.max(0, groupsF2B.length - 1);

    const computeSpacing = (targetState: string) => {
      const pFrames = sortedFrames.filter((f, i) => states[i] === targetState && validSet.has(f.t));
      const totSec = sortedFrames.reduce((s, f, i) => (states[i] === targetState && validSet.has(f.t) ? s + dts[i] : s), 0);
      if (totSec < MIN_SAMPLE_SEC || !pFrames.length) {
        return {
          team_width_m: null,
          team_length_m: null,
          horizontal_spacing_m: null,
          vertical_spacing_m: null,
          line_1_to_2_gap_m: null,
          line_2_to_3_gap_m: null,
          defensive_line_height_m: null,
          frames_used: 0,
          reason: `Insufficient sample (${totSec.toFixed(1)}s < ${MIN_SAMPLE_SEC}s)`,
        };
      }
      const ws: number[] = [];
      const ls: number[] = [];
      const hs: number[] = [];
      const vs: number[] = [];
      const g12: number[] = [];
      const g23: number[] = [];
      const dh: number[] = [];

      for (const f of pFrames) {
        const rows = (tracksByT.get(f.t) ?? []).filter((r) => r.team === team && r.cls === 'player');
        if (rows.length < MIN_VIS) continue;
        const pts = rows.map((r) => {
          const [rx, ry] = toTeamXY(r.x, r.y, r.period, team);
          return { rx, ry, slot: r.role_slot };
        });
        const xs = pts.map((p) => p.rx);
        const ys = pts.map((p) => p.ry);
        ws.push(Math.max(...ys) - Math.min(...ys));
        ls.push(Math.max(...xs) - Math.min(...xs));

        const byLine = new Map<number, Array<{ rx: number; ry: number }>>();
        for (const p of pts) {
          const li = slotToLine.get(p.slot);
          if (li !== undefined) {
            const arr = byLine.get(li) ?? [];
            arr.push(p);
            byLine.set(li, arr);
          }
        }
        for (const arr of byLine.values()) {
          if (arr.length >= 2) {
            const sortedY = arr.map((p) => p.ry).sort((a, b) => a - b);
            for (let k = 1; k < sortedY.length; k++) hs.push(Math.abs(sortedY[k] - sortedY[k - 1]));
          }
        }
        for (let li = 0; li < groupsF2B.length - 1; li++) {
          const fp = byLine.get(li);
          const bp = byLine.get(li + 1);
          if (fp && bp) {
            for (const fpt of fp) {
              let bestDx = 0;
              let bestDy = Infinity;
              for (const bpt of bp) {
                const dy = Math.abs(bpt.ry - fpt.ry);
                if (dy < bestDy) {
                  bestDy = dy;
                  bestDx = Math.abs(fpt.rx - bpt.rx);
                }
              }
              vs.push(bestDx);
            }
          }
        }
        const meanX = (arr?: Array<{ rx: number }>) => (arr && arr.length ? arr.reduce((s, p) => s + p.rx, 0) / arr.length : null);
        const m0 = meanX(byLine.get(0));
        const m1 = meanX(byLine.get(1));
        const m2 = meanX(byLine.get(2));
        const mDef = meanX(byLine.get(defLineIdx));
        if (m0 !== null && m1 !== null) g12.push(m0 - m1);
        if (m1 !== null && m2 !== null) g23.push(m1 - m2);
        if (mDef !== null) dh.push(mDef);
      }
      const avg = (a: number[]) => (a.length ? Number((a.reduce((s, v) => s + v, 0) / a.length).toFixed(4)) : null);
      return {
        team_width_m: avg(ws),
        team_length_m: avg(ls),
        horizontal_spacing_m: avg(hs),
        vertical_spacing_m: avg(vs),
        line_1_to_2_gap_m: avg(g12),
        line_2_to_3_gap_m: avg(g23),
        defensive_line_height_m: avg(dh),
        frames_used: ws.length,
      };
    };

    // Ball zone dwell time
    const computeZones = (targetState: string) => {
      const blk = emptyZoneBlock();
      let tot = 0;
      sortedFrames.forEach((fm, i) => {
        if (states[i] !== targetState) return;
        const ball = (tracksByT.get(fm.t) ?? []).find((r) => r.cls === 'ball' && !r.airborne_suspected);
        if (!ball) return;
        const [bxRaw, byRaw] = toTeamXY(ball.x, ball.y, ball.period, team);
        const bx = Math.max(0, Math.min(PITCH_L, bxRaw));
        const by = Math.max(0, Math.min(PITCH_W, byRaw));
        const dt = dts[i];
        tot += dt;

        const third = bx < 35 ? 'defensive' : bx < 70 ? 'middle' : 'attacking';
        blk.thirds[third].sec += dt;

        const lane =
          by < 13.84 ? 'left' : by < 24.84 ? 'half_left' : by < 43.16 ? 'center' : by < 54.16 ? 'half_right' : 'right';
        blk.lanes[lane].sec += dt;

        const col = Math.min(5, Math.floor(bx / (PITCH_L / 6)));
        const row = Math.min(2, Math.floor(by / (PITCH_W / 3)));
        const zid = String(col * 3 + row + 1);
        blk.zones18[zid].sec += dt;
      });
      blk.total_sec = Number(tot.toFixed(4));
      if (tot > 0) {
        for (const grp of [blk.thirds, blk.lanes, blk.zones18]) {
          for (const k of Object.keys(grp)) {
            const entry = (grp as any)[k];
            entry.pct = Number(((entry.sec / tot) * 100).toFixed(2));
            entry.sec = Number(entry.sec.toFixed(4));
          }
        }
      }
      if (tot < MIN_SAMPLE_SEC) {
        (blk as any).reason = `Low sample (${tot.toFixed(2)}s < ${MIN_SAMPLE_SEC}s)`;
      }
      return blk;
    };

    teamsOut[team] = {
      coverage: {
        mean_visible_field_players: framePts.length
          ? Number((framePts.reduce((s, p) => s + p.length, 0) / framePts.length).toFixed(3))
          : 0,
        frames_used: useTs.length,
      },
      formation: {
        overall: classifyFormation(obsCoords, valSec),
        in_possession: classifyFormation(inCoords, inSec),
        out_of_possession: classifyFormation(outCoords, outSec),
      },
      roles: rolesOut,
      player_avg_positions: playersOut,
      spacing: {
        in_possession: computeSpacing(team),
        out_of_possession: computeSpacing(opp),
      },
      ball_zone_time: {
        in_possession: computeZones(team),
        out_of_possession_opponent_ball: computeZones(opp),
      },
    };
  }

  const startSec = nF ? sortedFrames[0].t : 0;
  const endSec = nF ? sortedFrames[nF - 1].t + dts[nF - 1] : 0;
  // v3: phases, turnovers, sequences, settled formations (same rules as the server)
  const v3 = computeV3Blocks(tracks, sortedFrames, homeDirs, (pts) => classifyFormation(pts), ps);
  for (const tm of ['home', 'away'] as const) teamsOut[tm] = { ...(teamsOut[tm] ?? {}), ...(v3.teams[tm] ?? {}) };

  const metrics = {
    schema_version: '2.1.0',
    ...v3.top,
    segment: {
      label: `Sequence ${startSec.toFixed(0)}s-${endSec.toFixed(0)}s`,
      start_sec: Number(startSec.toFixed(3)),
      end_sec: Number(endSec.toFixed(3)),
      periods: Array.from(periodsSet).sort((a, b) => a - b),
    },
    quality: {
      valid_frame_ratio: nF ? Number((anyValidCount / nF).toFixed(4)) : 0,
      mean_homography_quality: nF ? Number((hqSum / nF).toFixed(4)) : 0,
      ball_detected_ratio: nF ? Number((ballDetCount / nF).toFixed(4)) : 0,
    },
    possession: {
      home_sec: Number(possSec.home_sec.toFixed(4)),
      away_sec: Number(possSec.away_sec.toFixed(4)),
      contested_sec: Number(possSec.contested_sec.toFixed(4)),
      loose_sec: Number(possSec.loose_sec.toFixed(4)),
      dead_sec: Number(possSec.dead_sec.toFixed(4)),
    },
    teams: teamsOut,
  };

  (metrics as any).insights = buildInsights(metrics, tracks, ps);
  return { metrics, enrichedTracks: tracks };
}
