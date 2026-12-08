import { describe, expect, it } from 'vitest';
import { computeTacticalMetrics } from '../engine/analytics';
import { computeHomography, projectPoint, reprojectTracksWithKeyframes } from '../engine/homography';
import { generateSyntheticMatch } from '../engine/synthetic';
import { useProjectStore } from '../store/projectStore';

describe('Standalone Browser Analytics Engine', () => {
  it('computes 4-4-2 and 4-2-3-1 formations, spacing, possession, and 18 zones without backend', () => {
    const m442 = generateSyntheticMatch({ formation: '4-4-2', durationSec: 30, fps: 10 });
    const { metrics } = computeTacticalMetrics(m442.tracks, m442.frames, { periods: m442.groundTruth.periods });
    expect(metrics.teams.home.formation.overall.string).toBe('4-4-2');
    expect(Math.abs(metrics.teams.home.spacing.in_possession.team_width_m - m442.groundTruth.teamWidthM)).toBeLessThanOrEqual(0.1);
    expect(metrics.possession.home_sec).toBeGreaterThanOrEqual(11.0);
    expect(metrics.possession.contested_sec).toBeCloseTo(3.0, 0);
    expect(Object.keys(metrics.teams.home.ball_zone_time.in_possession.zones18)).toHaveLength(18);

    const m4231 = generateSyntheticMatch({
      formation: '4-2-3-1',
      durationSec: 30,
      fps: 10,
      occlusionRatio: 0.35,
      noiseM: 1.5,
      seed: 101,
    });
    const res4231 = computeTacticalMetrics(m4231.tracks, m4231.frames, { periods: m4231.groundTruth.periods });
    expect(res4231.metrics.teams.home.formation.overall.string).toBe('4-2-3-1');
  });

  it('solves 4-point homography and reprojects tracks in browser', () => {
    const H = computeHomography(
      [
        [40, 30],
        [600, 30],
        [600, 330],
        [40, 330],
      ],
      [
        [0, 0],
        [105, 0],
        [105, 68],
        [0, 68],
      ],
    );
    const [mx, my] = projectPoint(H, 320, 180);
    expect(mx).toBeCloseTo(52.5, 1);
    expect(my).toBeCloseTo(34.0, 1);

    const m = generateSyntheticMatch({ formation: '4-3-3', durationSec: 10, fps: 5 });
    const { tracks, frames } = reprojectTracksWithKeyframes(m.tracks, m.frames, [
      {
        t: 0,
        image_pts: [
          [0, 0],
          [1050, 0],
          [1050, 680],
          [0, 680],
        ],
        pitch_pts: [
          [0, 0],
          [105, 0],
          [105, 68],
          [0, 68],
        ],
      },
    ]);
    expect(tracks.length).toBe(m.tracks.length);
    expect(frames[0].homography_quality).toBe(0.95);
  });

  it('loadDemoLocal and recalculateLocal run purely in Zustand store', () => {
    const { metrics } = useProjectStore.getState().loadDemoLocal('4-3-3', 20);
    expect(metrics.teams.home.formation.overall.string).toBe('4-3-3');

    const updated = useProjectStore.getState().recalculateLocal({
      roster: [
        {
          player_key: 'home#101',
          track_ids: [101],
          team: 'home',
          number: 99,
          number_source: 'user',
          name: 'Browser Player',
          position_override: 'CAM',
        },
      ],
    });
    const p = updated.teams.home.player_avg_positions.find((x: any) => x.player_key === 'home#101');
    expect(p.primary_position).toBe('CAM');
    expect(p.jersey_num).toBe(99);
  });
});
