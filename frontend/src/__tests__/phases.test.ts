import { describe, expect, it } from 'vitest';
import { computeTacticalMetrics } from '../engine/analytics';
import { generateLiveMatch } from '../engine/liveDemo';
import { rawToVertical, toVertical } from '../engine/phases';

describe('v3 phase engine (browser port)', () => {
  const live = generateLiveMatch({ formation: '4-4-2' });
  const ps = { pitch: { length_m: 105, width_m: 68 }, periods: live.periods, id_merges: [], roster: [] };
  const { metrics } = computeTacticalMetrics(live.tracks, live.frames, ps);

  it('finds turnovers in the scripted zones and no turnover at the goal kick', () => {
    const won = metrics.teams.home.turnovers.filter((e: any) => e.kind === 'won');
    const lost = metrics.teams.home.turnovers.filter((e: any) => e.kind === 'lost');
    expect(won.map((e: any) => e.zone).sort()).toEqual(['high', 'mid']);
    expect(lost.length).toBe(1);
    expect(lost[0].zone).toBe('mid');
    expect(won.every((e: any) => Math.abs(e.t - 39.4) > 2)).toBe(true);
  });

  it('labels sequences for every phase and both teams', () => {
    for (const tm of ['home', 'away'] as const) {
      const seqs = metrics.teams[tm].sequences;
      expect(seqs.length).toBeGreaterThanOrEqual(3);
      expect(seqs[0].label).toMatch(/^\d\d:\d\d-\d\d:\d\d_(공격장면|수비장면|공격전환|수비전환)\d+$/);
    }
    const phases = new Set(metrics.teams.home.phases_per_frame);
    for (const p of ['in_possession', 'out_of_possession', 'attacking_transition', 'defensive_transition', 'dead_ball']) expect(phases.has(p)).toBe(true);
  });

  it('builds settled attack and defence formations with portrait coordinates', () => {
    const sf = metrics.teams.home.settled_formations;
    expect(sf.attack.players.length).toBe(11);
    expect(sf.defense.players.length).toBe(11);
    // attacking shape sits higher up the pitch than the defending block
    expect(sf.attack.centroid.x).toBeGreaterThan(sf.defense.centroid.x + 5);
    for (const p of sf.attack.players) expect(p.vy).toBeCloseTo(105 - p.x, 1);
  });

  it('rotates a right-to-left team by 180 degrees instead of mirroring', () => {
    // a right-to-left team's left back stands near y = 68 - 8 in raw coords
    const [vx, vy] = rawToVertical(105 - 20, 68 - 8, false);
    expect([vx, vy]).toEqual(toVertical(20, 8));
    expect(vx).toBeLessThan(34); // still on the left of the portrait board
  });

  it('writes four insight briefings per team with diagram data', () => {
    for (const tm of ['home', 'away'] as const) {
      const ins = metrics.insights[tm];
      expect(ins.map((i: any) => i.id)).toEqual(['structure', 'entries', 'hubs', 'transitions']);
      for (const i of ins) expect(i.summary_text.length).toBeGreaterThan(20);
    }
    expect(metrics.insights.home[3].metrics.turnovers_won).toBe(2);
  });
});
