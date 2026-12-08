import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PositionBadge } from '../components/PositionBadge';
import { BOARD_H, BOARD_W, PITCH_BOX, PITCH_BOX_LANDSCAPE, interpolateFrameTracks, pitchToBoard } from '../components/TacticalBoard';
import { useProjectStore } from '../store/projectStore';

describe('TactiX Frontend Unit Tests', () => {
  it('maps pitch metres to the landscape board like the TV picture (far touchline on top)', () => {
    const b = PITCH_BOX_LANDSCAPE;
    const leftGoal = pitchToBoard(0, 34, false, 'landscape');
    expect(leftGoal.x).toBeCloseTo(b.x, 1);
    expect(leftGoal.y).toBeCloseTo(b.y + b.h / 2, 1);
    const farRightCorner = pitchToBoard(105, 0, false, 'landscape');
    expect(farRightCorner.x).toBeCloseTo(b.x + b.w, 1);
    expect(farRightCorner.y).toBeCloseTo(b.y, 1);
    // 105 x 68 keeps its aspect ratio
    expect(b.w / b.h).toBeCloseTo(105 / 68, 2);
    // flipped direction mirrors both axes
    const flipped = pitchToBoard(0, 0, true, 'landscape');
    expect(flipped.x).toBeCloseTo(b.x + b.w, 1);
    expect(flipped.y).toBeCloseTo(b.y + b.h, 1);
  });


  it('rotates 105x68 data coordinates to vertical portrait board (attack up)', () => {
    // Own goal center (x=0, y=34) -> bottom center of pitch
    const ownGoal = pitchToBoard(0, 34);
    expect(ownGoal.x).toBeCloseTo(PITCH_BOX.x + PITCH_BOX.w / 2, 1);
    expect(ownGoal.y).toBeCloseTo(PITCH_BOX.y + PITCH_BOX.h, 1);

    // Opponent goal center (x=105, y=34) -> top center of pitch
    const oppGoal = pitchToBoard(105, 34);
    expect(oppGoal.x).toBeCloseTo(PITCH_BOX.x + PITCH_BOX.w / 2, 1);
    expect(oppGoal.y).toBeCloseTo(PITCH_BOX.y, 1);

    // Bounds check
    expect(BOARD_W).toBeGreaterThan(0);
    expect(BOARD_H).toBeGreaterThan(BOARD_W);
  });

  it('interpolates player and ball coordinates and shows ghost markers within 1s', () => {
    const rows: any[] = [
      { t: 0, period: 1, track_id: 10, role_slot: 1, jersey_num: 10, cls: 'player', team: 'home', x: 20, y: 30, px_x: 0, px_y: 0, conf: 1, interpolated: false, airborne_suspected: false },
      { t: 1, period: 1, track_id: 10, role_slot: 1, jersey_num: 10, cls: 'player', team: 'home', x: 30, y: 40, px_x: 0, px_y: 0, conf: 1, interpolated: false, airborne_suspected: false },
      { t: 0, period: 1, track_id: 20, role_slot: 2, jersey_num: 4, cls: 'player', team: 'home', x: 15, y: 20, px_x: 0, px_y: 0, conf: 1, interpolated: false, airborne_suspected: false },
      { t: 0, period: 1, track_id: -1, role_slot: -1, jersey_num: -1, cls: 'ball', team: 'none', x: 20, y: 30, px_x: 0, px_y: 0, conf: 1, interpolated: false, airborne_suspected: false },
      { t: 1, period: 1, track_id: -1, role_slot: -1, jersey_num: -1, cls: 'ball', team: 'none', x: 40, y: 30, px_x: 0, px_y: 0, conf: 1, interpolated: false, airborne_suspected: false },
    ];
    const mid = interpolateFrameTracks(rows, 0.5);
    const p10 = mid.players.find((p) => p.track_id === 10);
    expect(p10?.x).toBeCloseTo(25, 1);
    expect(p10?.y).toBeCloseTo(35, 1);
    expect(p10?.ghost).toBe(false);

    // Track 20 was only at t=0; at t=0.5 it should appear as a ghost marker
    const p20 = mid.players.find((p) => p.track_id === 20);
    expect(p20?.ghost).toBe(true);
    expect(mid.ball?.x).toBeCloseTo(30, 1);
  });

  it('PositionBadge displays English abbr and opens Korean popover on click', () => {
    render(<PositionBadge position="RB" shares={{ RB: 0.78, RM: 0.15 }} />);
    const btn = screen.getByRole('button', { name: 'RB' });
    expect(btn).toBeInTheDocument();
    expect(screen.queryByText('오른쪽 풀백')).not.toBeInTheDocument();

    fireEvent.click(btn);
    expect(screen.getByText('오른쪽 풀백')).toBeInTheDocument();
    expect(screen.getByText(/RB 78%/)).toBeInTheDocument();

    fireEvent.click(btn);
    expect(screen.queryByText('오른쪽 풀백')).not.toBeInTheDocument();
  });

  it('serializes and restores projectState cleanly in projectStore', () => {
    const sample = {
      schema_version: '2.0.0',
      project_id: 'test-proj',
      ui: { board_overlays: ['avg_formation'], playback_rate: 1.5, label_mode: 'position' },
      telestration_layers: [{ id: 'l1', type: 'ring', t_start: 1, t_end: 3, style: {} }],
      calibration: { keyframes: [] },
    };
    useProjectStore.getState().setProjectState(sample);
    const serialized = useProjectStore.getState().serializeProjectState();
    useProjectStore.getState().setProjectState(null);
    const restored = useProjectStore.getState().restoreProjectState(serialized);
    expect(restored.project_id).toBe('test-proj');
    expect(useProjectStore.getState().playbackRate).toBe(1.5);
    expect(useProjectStore.getState().labelMode).toBe('position');
  });
});
