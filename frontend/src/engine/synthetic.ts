/**
 * Deterministic TypeScript synthetic tracking + frame_meta generator for standalone browser demos.
 * Mirrors backend/tests/fixtures/synthetic/generator.py.
 */
import type { TrackRow } from '../store/projectStore';
import type { FrameMetaRow } from './homography';

export type FormationName = '4-4-2' | '4-3-3' | '4-2-3-1' | '3-5-2';

export const FORMATIONS: Record<FormationName, Array<[string, number, number]>> = {
  '4-4-2': [
    ['GK', 5.0, 34.0],
    ['LB', 24.0, 8.0],
    ['LCB', 22.0, 24.0],
    ['RCB', 22.0, 44.0],
    ['RB', 24.0, 60.0],
    ['LM', 45.0, 9.0],
    ['LCM', 43.0, 26.0],
    ['RCM', 43.0, 42.0],
    ['RM', 45.0, 59.0],
    ['LST', 68.0, 26.0],
    ['RST', 68.0, 42.0],
  ],
  '4-3-3': [
    ['GK', 5.0, 34.0],
    ['LB', 24.0, 8.0],
    ['LCB', 22.0, 24.0],
    ['RCB', 22.0, 44.0],
    ['RB', 24.0, 60.0],
    ['LCM', 44.0, 20.0],
    ['CM', 42.0, 34.0],
    ['RCM', 44.0, 48.0],
    ['LW', 66.0, 10.0],
    ['ST', 70.0, 34.0],
    ['RW', 66.0, 58.0],
  ],
  '4-2-3-1': [
    ['GK', 5.0, 34.0],
    ['LB', 22.0, 8.0],
    ['LCB', 20.0, 24.0],
    ['RCB', 20.0, 44.0],
    ['RB', 22.0, 60.0],
    ['LDM', 37.0, 25.0],
    ['RDM', 37.0, 43.0],
    ['LAM', 55.0, 11.0],
    ['CAM', 55.0, 34.0],
    ['RAM', 55.0, 57.0],
    ['ST', 73.0, 34.0],
  ],
  '3-5-2': [
    ['GK', 5.0, 34.0],
    ['LCB', 22.0, 19.0],
    ['CB', 21.0, 34.0],
    ['RCB', 22.0, 49.0],
    ['LM', 44.0, 7.0],
    ['LCM', 42.0, 22.0],
    ['CM', 41.0, 34.0],
    ['RCM', 42.0, 46.0],
    ['RM', 44.0, 61.0],
    ['LST', 68.0, 26.0],
    ['RST', 68.0, 42.0],
  ],
};

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export interface SyntheticMatchResult {
  tracks: TrackRow[];
  frames: FrameMetaRow[];
  groundTruth: {
    formation: FormationName;
    homePositions: Record<number, string>;
    teamWidthM: number;
    teamLengthM: number;
    periods: Array<{ period: number; start_sec: number; end_sec: number; home_attack_direction: 'ltr' | 'rtl' }>;
  };
}

export function generateSyntheticMatch(opts: {
  formation?: FormationName;
  awayFormation?: FormationName;
  durationSec?: number;
  fps?: number;
  occlusionRatio?: number;
  noiseM?: number;
  homeDirection?: 'ltr' | 'rtl';
  seed?: number;
} = {}): SyntheticMatchResult {
  const formation = opts.formation ?? '4-4-2';
  const awayFormation = opts.awayFormation ?? '4-3-3';
  const durationSec = opts.durationSec ?? 30;
  const fps = opts.fps ?? 10;
  const occlusionRatio = opts.occlusionRatio ?? 0;
  const noiseM = opts.noiseM ?? 0;
  const homeDir = opts.homeDirection ?? 'ltr';
  const rng = mulberry32(opts.seed ?? 42);

  const homeTpl = FORMATIONS[formation];
  const awayTpl = FORMATIONS[awayFormation];
  const dt = 1 / fps;
  const nFrames = Math.round(durationSec * fps);
  const scale = durationSec / 30;

  const tracks: TrackRow[] = [];
  const frames: FrameMetaRow[] = [];
  const homePositions: Record<number, string> = {};
  homeTpl.forEach(([pos], idx) => {
    homePositions[100 + idx] = pos;
  });

  const flipRtl = (x: number, y: number): [number, number] => [105 - x, 68 - y];
  const awayDir = homeDir === 'ltr' ? 'rtl' : 'ltr';

  for (let fi = 0; fi < nFrames; fi++) {
    const t = Number((fi * dt).toFixed(4));
    const ts = t / scale;
    const shiftX = noiseM === 0 ? 0 : 2.0 * Math.sin(0.3 * t);
    const shiftY = noiseM === 0 ? 0 : 1.5 * Math.cos(0.25 * t);

    let ballPresent = true;
    let bxH = 52.5;
    let byH = 34.0;
    let contestedFlag = false;

    if (ts < 6.0) {
      const [, mx, my] = homeTpl[6];
      bxH = mx + 1.0;
      byH = my;
    } else if (ts < 12.0) {
      const stIdx = formation === '4-2-3-1' ? 10 : 9;
      const [, sx, sy] = homeTpl[stIdx];
      bxH = Math.max(70.2, sx);
      byH = sy;
    } else if (ts < 22.0) {
      const [, ax, ay] = awayTpl[5];
      bxH = 105 - ax;
      byH = 68 - ay;
    } else if (ts < 25.0) {
      bxH = 68.0;
      byH = 26.0;
      contestedFlag = true;
    } else if (ts < 28.0) {
      bxH = 52.5;
      byH = 2.0;
    } else {
      ballPresent = false;
    }

    const wideFrame = occlusionRatio === 0 || rng() < 0.25;
    const keepHome = new Set<number>([0]);
    const keepAway = new Set<number>([0]);
    if (wideFrame) {
      for (let i = 1; i < homeTpl.length; i++) keepHome.add(i);
      for (let i = 1; i < awayTpl.length; i++) keepAway.add(i);
    } else {
      const effOcc = Math.min(0.65, occlusionRatio / 0.75);
      const keepProb = 1 - effOcc;
      for (let i = 1; i < homeTpl.length; i++) {
        if (rng() < keepProb || keepHome.size < 7) keepHome.add(i);
      }
      for (let i = 1; i < awayTpl.length; i++) {
        if (rng() < keepProb || keepAway.size < 7) keepAway.add(i);
      }
    }

    let visH = 0;
    homeTpl.forEach(([pos, rx, ry], i) => {
      if (!keepHome.has(i)) return;
      let px = rx + shiftX;
      let py = ry + shiftY;
      if (noiseM > 0) {
        px += (rng() * 2 - 1) * noiseM;
        py += (rng() * 2 - 1) * noiseM;
      }
      px = Math.max(0.5, Math.min(104.5, px));
      py = Math.max(0.5, Math.min(67.5, py));
      const [rawX, rawY] = homeDir === 'rtl' ? flipRtl(px, py) : [px, py];
      const cls = pos === 'GK' ? 'goalkeeper' : 'player';
      if (cls === 'player') visH++;
      tracks.push({
        t,
        period: 1,
        track_id: 100 + i,
        role_slot: -1,
        jersey_num: i + 1,
        cls,
        team: 'home',
        x: rawX,
        y: rawY,
        px_x: rawX * 10,
        px_y: rawY * 10,
        conf: 0.95,
        interpolated: false,
        airborne_suspected: false,
      });
    });

    let visA = 0;
    awayTpl.forEach(([pos, rx, ry], i) => {
      if (!keepAway.has(i)) return;
      let px = rx - shiftX;
      let py = ry - shiftY;
      if (contestedFlag && i === 2) {
        [px, py] = flipRtl(bxH, byH);
      }
      if (noiseM > 0) {
        px += (rng() * 2 - 1) * noiseM;
        py += (rng() * 2 - 1) * noiseM;
      }
      px = Math.max(0.5, Math.min(104.5, px));
      py = Math.max(0.5, Math.min(67.5, py));
      const [rawX, rawY] = awayDir === 'rtl' ? flipRtl(px, py) : [px, py];
      const cls = pos === 'GK' ? 'goalkeeper' : 'player';
      if (cls === 'player') visA++;
      tracks.push({
        t,
        period: 1,
        track_id: 200 + i,
        role_slot: -1,
        jersey_num: i + 1,
        cls,
        team: 'away',
        x: rawX,
        y: rawY,
        px_x: rawX * 10,
        px_y: rawY * 10,
        conf: 0.95,
        interpolated: false,
        airborne_suspected: false,
      });
    });

    if (ballPresent) {
      const [rawBx, rawBy] = homeDir === 'rtl' ? flipRtl(bxH, byH) : [bxH, byH];
      tracks.push({
        t,
        period: 1,
        track_id: -1,
        role_slot: -1,
        jersey_num: -1,
        cls: 'ball',
        team: 'none',
        x: rawBx,
        y: rawBy,
        px_x: rawBx * 10,
        px_y: rawBy * 10,
        conf: 0.9,
        interpolated: false,
        airborne_suspected: false,
      });
    }

    frames.push({
      t,
      scene_cut: false,
      homography_quality: 0.95,
      H: [1, 0, 0, 0, 1, 0, 0, 0, 1],
      visible_home: visH,
      visible_away: visA,
    });
  }

  const outfield = homeTpl.slice(1);
  const xs = outfield.map((p) => p[1]);
  const ys = outfield.map((p) => p[2]);

  return {
    tracks,
    frames,
    groundTruth: {
      formation,
      homePositions,
      teamWidthM: Math.max(...ys) - Math.min(...ys),
      teamLengthM: Math.max(...xs) - Math.min(...xs),
      periods: [{ period: 1, start_sec: 0, end_sec: durationSec, home_attack_direction: homeDir }],
    },
  };
}
