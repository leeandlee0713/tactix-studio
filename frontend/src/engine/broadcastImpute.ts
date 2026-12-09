/**
 * Off-screen player imputation for broadcast footage (TS twin of backend app/broadcast/imputation.py).
 *
 * A broadcast camera shows only part of the pitch. For every team and every tactical frame the players we do not see
 * are placed by: formation slot anchors -> a block transform (centre + stretch) fitted to the players we do see and
 * to priors from the ball -> blended with where that player was last seen -> pushed out of the camera's view
 * (if he were inside it we would have seen him) -> clamped to the pitch.
 * Inferred players always carry status 'inferred' and a confidence in [0.15, 0.85].
 */
import slotsRaw from '../../../shared/formation_slots.json';
import type { BroadcastPlayer, Pt } from './broadcastTypes';

export type SlotTemplate = Array<[string, number, number]>;
export const FORMATION_SLOTS: Record<string, SlotTemplate> = Object.fromEntries(
  Object.entries(slotsRaw).filter(([k]) => !k.startsWith('_')),
) as Record<string, SlotTemplate>;
export const BROADCAST_FORMATIONS = Object.keys(FORMATION_SLOTS);

export const PITCH_L = 105;
export const PITCH_W = 68;

export const IMPUTE_CONFIG = {
  /** prior on the block's stretch: outfield spread relative to the template */
  k_prior: 0.9,
  /** ridge weights: centre prior (per m^2) and stretch prior */
  lambda_centre: 0.6,
  lambda_stretch: 220,
  /** last-seen memory half life (s) */
  memory_tau: 6,
  /** confidence decay of the memory (s) */
  conf_tau: 20,
  /** how far outside the field of view an inferred player is placed (m) */
  fov_margin: 1,
};

// ---------- geometry -------------------------------------------------------------------------
export function pointInPolygon(p: Pt, poly: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi + 1e-12) + xi) inside = !inside;
  }
  return inside;
}

/** Nearest point on the polygon boundary, and the outward direction there. */
function nearestOnBoundary(p: Pt, poly: Pt[]): { q: Pt; d: number } {
  let best: { q: Pt; d: number } = { q: poly[0], d: Infinity };
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    const abx = b[0] - a[0];
    const aby = b[1] - a[1];
    const L = abx * abx + aby * aby || 1e-9;
    const u = Math.max(0, Math.min(1, ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / L));
    const q: Pt = [a[0] + u * abx, a[1] + u * aby];
    const d = Math.hypot(p[0] - q[0], p[1] - q[1]);
    if (d < best.d) best = { q, d };
  }
  return best;
}

export function clampPitch(p: Pt, margin = 0.5): Pt {
  return [Math.max(margin, Math.min(PITCH_L - margin, p[0])), Math.max(margin, Math.min(PITCH_W - margin, p[1]))];
}

/** Push a point that lies inside the camera view to just outside it, then keep it on the pitch. */
export function pushOutsideFov(p: Pt, poly: Pt[] | null, margin = IMPUTE_CONFIG.fov_margin): Pt {
  let out = clampPitch(p);
  if (!poly || poly.length < 3 || !pointInPolygon(out, poly)) return out;
  // candidate exits: the nearest boundary point, and straight left / right along the length (always reachable)
  const cands: Pt[] = [];
  const { q } = nearestOnBoundary(out, poly);
  const dx = q[0] - out[0];
  const dy = q[1] - out[1];
  const n = Math.hypot(dx, dy) || 1;
  cands.push([q[0] + (dx / n) * margin, q[1] + (dy / n) * margin]);
  const xs = poly.map((v) => v[0]);
  cands.push([Math.min(...xs) - margin, out[1]], [Math.max(...xs) + margin, out[1]]);
  let best: Pt | null = null;
  let bestD = Infinity;
  for (const c of cands) {
    const cc = clampPitch(c);
    if (pointInPolygon(cc, poly)) continue;
    const d = Math.hypot(cc[0] - out[0], cc[1] - out[1]);
    if (d < bestD) {
      bestD = d;
      best = cc;
    }
  }
  return best ?? out; // the view covers the whole width there: keep it (rare)
}

// ---------- team coordinates -----------------------------------------------------------------
/** Pitch -> team coordinates (the team attacks +u, its left touchline is v=0). */
export function toTeam(p: Pt, attacksLtr: boolean): Pt {
  return attacksLtr ? [p[0], p[1]] : [PITCH_L - p[0], PITCH_W - p[1]];
}
export const fromTeam = toTeam; // the map is its own inverse

// ---------- block model ----------------------------------------------------------------------
const MEAN_U = 44;
const MEAN_V = 34;

export interface Block {
  cu: number;
  cv: number;
  ku: number;
  kv: number;
}

export function blockPrior(ballTeam: Pt | null): Block {
  const bu = ballTeam ? ballTeam[0] : 52.5;
  const bv = ballTeam ? ballTeam[1] : 34;
  return { cu: 0.55 * bu + 14, cv: 34 + 0.35 * (bv - 34), ku: IMPUTE_CONFIG.k_prior, kv: IMPUTE_CONFIG.k_prior };
}

/** Ridge least squares for one axis: p = c + k * (a - mean). */
function fitAxis(as: number[], os: number[], c0: number, k0: number): [number, number] {
  const lc = IMPUTE_CONFIG.lambda_centre;
  const lk = IMPUTE_CONFIG.lambda_stretch;
  // normal equations for [c, k]
  let a11 = lc;
  let a12 = 0;
  let a22 = lk;
  let b1 = lc * c0;
  let b2 = lk * k0;
  for (let i = 0; i < as.length; i++) {
    const d = as[i];
    a11 += 1;
    a12 += d;
    a22 += d * d;
    b1 += os[i];
    b2 += d * os[i];
  }
  const det = a11 * a22 - a12 * a12;
  if (Math.abs(det) < 1e-9) return [c0, k0];
  const c = (b1 * a22 - b2 * a12) / det;
  const k = (a11 * b2 - a12 * b1) / det;
  return [c, Math.max(0.55, Math.min(1.35, k))];
}

export function fitBlock(anchors: Pt[], observed: Pt[], prior: Block): Block {
  const [cu, ku] = fitAxis(anchors.map((a) => a[0] - MEAN_U), observed.map((o) => o[0]), prior.cu, prior.ku);
  const [cv, kv] = fitAxis(anchors.map((a) => a[1] - MEAN_V), observed.map((o) => o[1]), prior.cv, prior.kv);
  return { cu, cv, ku, kv };
}

export function blockPoint(b: Block, a: Pt): Pt {
  return [b.cu + b.ku * (a[0] - MEAN_U), b.cv + b.kv * (a[1] - MEAN_V)];
}

function gkPoint(ballTeam: Pt | null): Pt {
  const bu = ballTeam ? ballTeam[0] : 52.5;
  const bv = ballTeam ? ballTeam[1] : 34;
  return [4 + 0.1 * bu, 34 + 0.18 * (bv - 34)];
}

// ---------- slot matching (players with no known slot) --------------------------------------
/** Greedy minimum-distance assignment of observed points to free slots (11x11 at most: greedy is within a few % of Hungarian here). */
export function assignSlots(points: Pt[], slotPts: Pt[], freeSlots: number[]): number[] {
  const pairs: Array<[number, number, number]> = [];
  points.forEach((p, i) => freeSlots.forEach((s) => pairs.push([Math.hypot(p[0] - slotPts[s][0], p[1] - slotPts[s][1]), i, s])));
  pairs.sort((a, b) => a[0] - b[0]);
  const out = new Array(points.length).fill(-1);
  const used = new Set<number>();
  for (const [, i, s] of pairs) {
    if (out[i] >= 0 || used.has(s)) continue;
    out[i] = s;
    used.add(s);
  }
  return out;
}

// ---------- the imputer ----------------------------------------------------------------------
export interface ImputeInput {
  t: number;
  team: 'home' | 'away';
  formation: string;
  attacksLtr: boolean;
  /** observed players of this team (pitch metres); slot -1 when unknown */
  observed: BroadcastPlayer[];
  ball: Pt | null;
  fov: Pt[] | null;
}

interface Memory {
  pos: Pt; // team coords
  centre: Pt; // block centre when seen
  t: number;
  id: number;
}

/** Plugin seam: a learned model (GNN / Transformer) can replace this class with the same impute() signature. */
export interface Imputer {
  readonly name: string;
  impute(inp: ImputeInput): BroadcastPlayer[];
  reset(): void;
}

export class FormationImputer implements Imputer {
  readonly name = 'formation-block-v1';
  private memory = new Map<string, Memory>(); // `${team}:${slot}`

  reset() {
    this.memory.clear();
  }

  /** Returns the inferred players (observed ones are not repeated). Observed players get their slot filled in place. */
  impute(inp: ImputeInput): BroadcastPlayer[] {
    const tmpl = FORMATION_SLOTS[inp.formation] ?? FORMATION_SLOTS['4-3-3'];
    const anchors: Pt[] = tmpl.map(([, u, v]) => [u, v]);
    const ballT = inp.ball ? toTeam(inp.ball, inp.attacksLtr) : null;
    const prior = blockPrior(ballT);

    const obsT = inp.observed.map((p) => toTeam([p.x, p.y], inp.attacksLtr));
    // slots of observed players: known, else matched against the prior block
    const taken = new Set(inp.observed.map((p) => p.slot ?? -1).filter((s) => s >= 0));
    const unknown = inp.observed.map((p, i) => ((p.slot ?? -1) < 0 ? i : -1)).filter((i) => i >= 0);
    if (unknown.length) {
      // a goalkeeper can only take slot 0, an outfield player never does
      const priorPts = anchors.map((a, s) => (s === 0 ? gkPoint(ballT) : blockPoint(prior, a)));
      const gkI = unknown.filter((i) => inp.observed[i].role === 'GK');
      const outI = unknown.filter((i) => inp.observed[i].role !== 'GK');
      const free = anchors.map((_, s) => s).filter((s) => s > 0 && !taken.has(s));
      const got = assignSlots(outI.map((i) => obsT[i]), priorPts, free);
      const pairs: Array<[number, number]> = outI.map((i, k) => [i, got[k]]);
      gkI.forEach((i, k) => pairs.push([i, k === 0 && !taken.has(0) ? 0 : -1]));
      for (const [i, s] of pairs) {
        inp.observed[i].slot = s;
        if (s >= 0) inp.observed[i].position = tmpl[s][0];
      }
    }

    // fit the outfield block to what we see
    const fitA: Pt[] = [];
    const fitO: Pt[] = [];
    inp.observed.forEach((p, i) => {
      const s = p.slot ?? -1;
      if (s > 0) {
        fitA.push(anchors[s]);
        fitO.push(obsT[i]);
      }
    });
    const block = fitBlock(fitA, fitO, prior);
    const centre: Pt = [block.cu, block.cv];
    const nObs = inp.observed.length;

    // remember what we saw
    inp.observed.forEach((p, i) => {
      const s = p.slot ?? -1;
      if (s >= 0) this.memory.set(`${inp.team}:${s}`, { pos: obsT[i], centre, t: inp.t, id: p.id });
    });

    const seen = new Set(inp.observed.map((p) => p.slot ?? -1));
    const out: BroadcastPlayer[] = [];
    for (let s = 0; s < anchors.length; s++) {
      if (seen.has(s)) continue;
      let pt: Pt = s === 0 ? gkPoint(ballT) : blockPoint(block, anchors[s]);
      const mem = this.memory.get(`${inp.team}:${s}`);
      let dt = Infinity;
      if (mem) {
        dt = Math.max(0, inp.t - mem.t);
        const w = Math.exp(-dt / IMPUTE_CONFIG.memory_tau);
        // where he was, moved with the team since then
        const carried: Pt = [mem.pos[0] + (centre[0] - mem.centre[0]), mem.pos[1] + (centre[1] - mem.centre[1])];
        pt = [w * carried[0] + (1 - w) * pt[0], w * carried[1] + (1 - w) * pt[1]];
      }
      const pitchPt = pushOutsideFov(clampPitch(fromTeam(pt, inp.attacksLtr)), inp.fov);
      const memTerm = Number.isFinite(dt) ? 0.6 * Math.exp(-dt / IMPUTE_CONFIG.conf_tau) : 0;
      const confidence = Math.max(0.15, Math.min(0.85, memTerm + 0.3 * Math.min(1, nObs / 10)));
      out.push({
        id: mem?.id ?? (inp.team === 'home' ? 100 : 200) + s,
        team: inp.team,
        role: s === 0 ? 'GK' : 'PLAYER',
        slot: s,
        position: tmpl[s][0],
        jersey: -1,
        x: round2(pitchPt[0]),
        y: round2(pitchPt[1]),
        status: 'inferred',
        confidence: round2(confidence),
      });
    }
    return out;
  }
}

export const round2 = (v: number) => Math.round(v * 100) / 100;
