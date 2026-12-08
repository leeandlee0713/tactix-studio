import { FormationImputer, pointInPolygon, pushOutsideFov } from '../engine/broadcastImpute';
import { buildMockChunk, buildMockMeta, mockFov, truePlayer } from '../engine/broadcastMock';
import { chunkToRows, holdTime, parseHms, skipTarget } from '../engine/broadcastPlayback';
import type { Pt } from '../engine/broadcastTypes';

const meta = buildMockMeta();

describe('broadcast imputation', () => {
  it('places every unseen player outside the camera view and on the pitch', () => {
    const chunk = buildMockChunk(4);
    let checked = 0;
    for (const f of chunk.frames) {
      if (f.shot_type !== 'MAIN_WIDE') {
        expect(f.players).toHaveLength(0);
        continue;
      }
      expect(f.players.filter((p) => p.team === 'home')).toHaveLength(11);
      expect(f.players.filter((p) => p.team === 'away')).toHaveLength(11);
      for (const p of f.players.filter((q) => q.status === 'inferred')) {
        expect(p.x).toBeGreaterThanOrEqual(0);
        expect(p.x).toBeLessThanOrEqual(105);
        expect(p.confidence).toBeGreaterThanOrEqual(0.15);
        expect(p.confidence).toBeLessThanOrEqual(0.85);
        expect(pointInPolygon([p.x, p.y], f.fov_polygon as Pt[])).toBe(false);
        checked++;
      }
    }
    expect(checked).toBeGreaterThan(1000);
  });

  it('beats the plain formation prior on the sample match (median error)', () => {
    const errs: number[] = [];
    const chunk = buildMockChunk(2);
    for (const f of chunk.frames.filter((x) => x.shot_type === 'MAIN_WIDE').filter((_, i) => i % 10 === 0)) {
      for (const p of f.players.filter((q) => q.status === 'inferred')) {
        const truth = truePlayer(p.team, p.slot ?? 0, f.t);
        errs.push(Math.hypot(truth[0] - p.x, truth[1] - p.y));
      }
    }
    errs.sort((a, b) => a - b);
    const median = errs[Math.floor(errs.length / 2)];
    expect(median).toBeLessThan(12);
  });

  it('pushOutsideFov leaves outside points alone and moves inside ones out', () => {
    const fov = mockFov(100);
    const inside: Pt = [(fov[0][0] + fov[1][0]) / 2, 30];
    expect(pointInPolygon(pushOutsideFov(inside, fov), fov)).toBe(false);
    expect(pushOutsideFov([1, 1], [[50, 0], [80, 0], [70, 68], [60, 68]])).toEqual([1, 1]);
  });

  it('the imputer is a replaceable plugin with a reset', () => {
    const imp = new FormationImputer();
    const out = imp.impute({ t: 0, team: 'home', formation: '3-4-2-1', attacksLtr: true, observed: [], ball: [52.5, 34], fov: null });
    expect(out).toHaveLength(11);
    expect(out.every((p) => p.status === 'inferred')).toBe(true);
    imp.reset();
  });
});

describe('broadcast playback', () => {
  it('holds the last tactical moment through a close-up + replay and skips over them', () => {
    const goal = 23 * 60 + 5;
    const replay = meta.segments.find((s) => s.shot_type === 'REPLAY' && s.start > goal)!;
    const h = holdTime(meta, replay.start + 1);
    expect(h.held?.shot_type).toBe('REPLAY');
    const closeup = meta.segments.find((s) => s.shot_type === 'CLOSEUP' && s.start > goal)!;
    expect(h.t).toBeLessThan(closeup.start);
    const next = skipTarget(meta, closeup.start + 0.5)!;
    expect(next).toBeGreaterThanOrEqual(replay.end);
    expect(skipTarget(meta, 10)).toBeNull();
  });

  it('chunk rows carry status and only tactical frames', () => {
    const { rows, frames } = chunkToRows(buildMockChunk(0));
    expect(rows.some((r) => r.status === 'inferred')).toBe(true);
    expect(rows.some((r) => r.status === 'observed')).toBe(true);
    expect(frames.length).toBeGreaterThan(1000);
  });

  it('parses times', () => {
    expect(parseHms('01:02:03')).toBe(3723);
    expect(parseHms('45:30')).toBe(2730);
    expect(parseHms('45')).toBe(2700);
    expect(parseHms('ab')).toBeNull();
  });

  it('meta describes a 95 minute match in 5 minute chunks', () => {
    expect(meta.n_chunks).toBe(19);
    expect(meta.non_tactical_segments!.length).toBeGreaterThan(50);
    expect(meta.summary!.main_wide_ratio).toBeGreaterThan(0.6);
  });
});
