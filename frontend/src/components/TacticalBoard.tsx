import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Rect, Stage, Text } from 'react-konva';
import { getPositionKo } from '../data/positions';
import { BoardOverlay, LabelMode, TrackRow, useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

export const BOARD_W = 540;
export const BOARD_H = 790;
export const PITCH_BOX = { x: 66.5, y: 111, w: 407, h: 628.5 }; // 1080x1580 FCY scaled 0.5x

/**
 * Rotate SPEC 105x68 (x=length 0..105, y=width 0..68) into FCY portrait board (own goal at bottom, attack ↑).
 */
export function pitchToBoard(xM: number, yM: number, flipRtl = false): { x: number; y: number } {
  const xm = flipRtl ? 105 - xM : xM;
  const ym = flipRtl ? 68 - yM : yM;
  const cx = Math.max(0, Math.min(105, xm));
  const cy = Math.max(0, Math.min(68, ym));
  return {
    x: PITCH_BOX.x + (cy / 68) * PITCH_BOX.w,
    y: PITCH_BOX.y + (1 - cx / 105) * PITCH_BOX.h,
  };
}

export interface InterpolatedMarker {
  key: string;
  track_id: number;
  team: 'home' | 'away' | 'none';
  cls: string;
  x: number;
  y: number;
  jersey_num: number;
  role_slot: number;
  ghost: boolean;
  alpha: number;
}

/**
 * Linearly interpolate tracking rows around `t`, showing recently-disappeared players as ghost markers for up to 1.0s (SPEC 8.4).
 */
export function interpolateFrameTracks(tracks: TrackRow[], t: number): {
  players: InterpolatedMarker[];
  ball: { x: number; y: number; trail: Array<{ x: number; y: number }> } | null;
} {
  if (!tracks.length) return { players: [], ball: null };

  // Find bracketing timestamps
  const timesSet = new Set<number>();
  for (const r of tracks) timesSet.add(r.t);
  const times = Array.from(timesSet).sort((a, b) => a - b);
  if (!times.length) return { players: [], ball: null };

  let tPrev = times[0];
  let tNext = times[times.length - 1];
  for (let i = 0; i < times.length; i++) {
    if (times[i] <= t) tPrev = times[i];
    if (times[i] >= t) {
      tNext = times[i];
      break;
    }
  }
  const alphaT = tNext > tPrev ? Math.max(0, Math.min(1, (t - tPrev) / (tNext - tPrev))) : 0;

  const byKeyPrev = new Map<string, TrackRow>();
  const byKeyNext = new Map<string, TrackRow>();
  const lastSeen = new Map<string, TrackRow>();
  const ballTrail: Array<{ x: number; y: number }> = [];
  let ballPrev: TrackRow | null = null;
  let ballNext: TrackRow | null = null;

  for (const r of tracks) {
    if (r.cls === 'ball') {
      if (r.t >= t - 2.0 && r.t <= t) ballTrail.push({ x: r.x, y: r.y });
      if (r.t === tPrev) ballPrev = r;
      if (r.t === tNext) ballNext = r;
      continue;
    }
    if (r.team === 'none') continue;
    const key = `${r.team}#${r.track_id}`;
    if (r.t === tPrev) byKeyPrev.set(key, r);
    if (r.t === tNext) byKeyNext.set(key, r);
    if (r.t <= t && t - r.t <= 1.0) {
      const ex = lastSeen.get(key);
      if (!ex || r.t > ex.t) lastSeen.set(key, r);
    }
  }

  const allKeys = new Set<string>([...byKeyPrev.keys(), ...byKeyNext.keys(), ...lastSeen.keys()]);
  const players: InterpolatedMarker[] = [];

  for (const key of allKeys) {
    const a = byKeyPrev.get(key);
    const b = byKeyNext.get(key);
    if (a && b) {
      players.push({
        key,
        track_id: a.track_id,
        team: a.team,
        cls: a.cls,
        x: a.x + (b.x - a.x) * alphaT,
        y: a.y + (b.y - a.y) * alphaT,
        jersey_num: a.jersey_num > 0 ? a.jersey_num : b.jersey_num,
        role_slot: a.role_slot >= 0 ? a.role_slot : b.role_slot,
        ghost: false,
        alpha: 1,
      });
    } else if (a && !b && t <= tPrev + 1e-6) {
      players.push({
        key,
        track_id: a.track_id,
        team: a.team,
        cls: a.cls,
        x: a.x,
        y: a.y,
        jersey_num: a.jersey_num,
        role_slot: a.role_slot,
        ghost: false,
        alpha: 1,
      });
    } else if (a && !b) {
      const dt = t - tPrev;
      players.push({
        key,
        track_id: a.track_id,
        team: a.team,
        cls: a.cls,
        x: a.x,
        y: a.y,
        jersey_num: a.jersey_num,
        role_slot: a.role_slot,
        ghost: true,
        alpha: Math.max(0.2, 0.7 - dt * 0.5),
      });
    } else if (!a && b && t >= tNext - 1e-6) {
      players.push({
        key,
        track_id: b.track_id,
        team: b.team,
        cls: b.cls,
        x: b.x,
        y: b.y,
        jersey_num: b.jersey_num,
        role_slot: b.role_slot,
        ghost: false,
        alpha: 1,
      });
    } else {
      const ghostRow = lastSeen.get(key);
      if (ghostRow) {
        const dt = t - ghostRow.t;
        players.push({
          key,
          track_id: ghostRow.track_id,
          team: ghostRow.team,
          cls: ghostRow.cls,
          x: ghostRow.x,
          y: ghostRow.y,
          jersey_num: ghostRow.jersey_num,
          role_slot: ghostRow.role_slot,
          ghost: true,
          alpha: Math.max(0.2, 0.7 - dt * 0.5),
        });
      }
    }
  }

  let ball: { x: number; y: number; trail: Array<{ x: number; y: number }> } | null = null;
  if (ballPrev && ballNext) {
    ball = {
      x: ballPrev.x + (ballNext.x - ballPrev.x) * alphaT,
      y: ballPrev.y + (ballNext.y - ballPrev.y) * alphaT,
      trail: ballTrail,
    };
  } else if (ballPrev || ballNext) {
    const bp = (ballPrev ?? ballNext)!;
    ball = { x: bp.x, y: bp.y, trail: ballTrail };
  }

  return { players, ball };
}

const OVERLAY_OPTIONS: Array<{ key: BoardOverlay; label: string }> = [
  { key: 'avg_formation_in', label: '평균 포메이션(공격)' },
  { key: 'avg_formation_out', label: '평균 포메이션(수비)' },
  { key: 'position_labels', label: '포지션 라벨' },
  { key: 'line_gaps', label: '라인 간격선 + 수치' },
  { key: 'ball_heatmap_in', label: '공격 공 체류 히트맵' },
  { key: 'ball_heatmap_out', label: '수비 상대 공 히트맵' },
  { key: 'trails', label: '이동 궤적' },
  { key: 'visibility', label: '가시성 표시' },
];

export const TacticalBoard: React.FC = () => {
  const {
    tracks,
    metrics,
    projectState,
    currentTime,
    duration,
    playing,
    playbackRate,
    labelMode,
    overlays,
    selectedTeam,
    setCurrentTime,
    setPlaying,
    setLabelMode,
    toggleOverlay,
    setSelectedTeam,
  } = useProjectStore();

  const [popover, setPopover] = useState<{
    x: number;
    y: number;
    position: string;
    shares?: Record<string, number>;
    label: string;
  } | null>(null);

  const rafRef = useRef<number | null>(null);
  const lastNowRef = useRef<number>(0);

  // rAF clock synced to currentTime (SPEC 8.4)
  useEffect(() => {
    if (!playing) {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      return;
    }
    lastNowRef.current = performance.now();
    const tick = (now: number) => {
      const dt = ((now - lastNowRef.current) / 1000) * playbackRate;
      lastNowRef.current = now;
      const cur = useProjectStore.getState().currentTime;
      const next = cur + dt;
      if (next >= duration) {
        setCurrentTime(0);
      } else {
        setCurrentTime(next);
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [playing, playbackRate, duration, setCurrentTime]);

  const homeDir = projectState?.periods?.[0]?.home_attack_direction ?? 'ltr';
  const flipHomeRtl = homeDir === 'rtl';

  const { players, ball } = useMemo(() => interpolateFrameTracks(tracks, currentTime), [tracks, currentTime]);

  // Lookup player metadata (primary_position, position_shares, name) by track_id
  const playerMetaByTrack = useMemo(() => {
    const map = new Map<string, any>();
    for (const tm of ['home', 'away'] as const) {
      for (const p of metrics?.teams?.[tm]?.player_avg_positions ?? []) {
        for (const tid of p.track_ids ?? []) {
          map.set(`${tm}#${tid}`, p);
        }
      }
    }
    return map;
  }, [metrics]);

  const slotPosByTeam = useMemo(() => {
    const out: Record<'home' | 'away', Map<number, string>> = { home: new Map(), away: new Map() };
    for (const tm of ['home', 'away'] as const) {
      for (const r of metrics?.teams?.[tm]?.roles ?? []) {
        out[tm].set(r.slot, r.position);
      }
    }
    return out;
  }, [metrics]);

  const teamMetrics = metrics?.teams?.[selectedTeam];
  const formTitle = teamMetrics?.formation?.overall?.string ?? teamMetrics?.formation?.in_possession?.string ?? 'TACTICS';
  const M = PITCH_BOX.w / 68;

  // 18-zone heatmap cells
  const heatmapBlock = overlays.ball_heatmap_in
    ? teamMetrics?.ball_zone_time?.in_possession?.zones18
    : overlays.ball_heatmap_out
    ? teamMetrics?.ball_zone_time?.out_of_possession_opponent_ball?.zones18
    : null;

  return (
    <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 flex flex-col gap-3">
      {/* Controls bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setSelectedTeam('home')}
            className={`px-3 py-1 rounded-lg text-xs font-semibold border transition ${
              selectedTeam === 'home' ? 'bg-[#22e1ff]/15 border-[#22e1ff] text-[#22e1ff]' : 'border-[#1b2740] text-[#8f9bb3]'
            }`}
          >
            HOME
          </button>
          <button
            type="button"
            onClick={() => setSelectedTeam('away')}
            className={`px-3 py-1 rounded-lg text-xs font-semibold border transition ${
              selectedTeam === 'away' ? 'bg-[#ff5d8f]/15 border-[#ff5d8f] text-[#ff5d8f]' : 'border-[#1b2740] text-[#8f9bb3]'
            }`}
          >
            AWAY
          </button>
        </div>

        <div className="flex items-center gap-1 bg-[#0e1626] p-1 rounded-lg border border-[#1b2740]">
          {(['number', 'position', 'name'] as LabelMode[]).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setLabelMode(mode)}
              className={`px-2.5 py-1 rounded text-xs transition ${
                labelMode === mode ? 'bg-[#22e1ff] text-[#062230] font-bold' : 'text-[#8f9bb3] hover:text-[#f3f6fb]'
              }`}
            >
              {mode === 'number' ? '등번호' : mode === 'position' ? '포지션' : '이름'}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => setPlaying(!playing)}
          className="px-3 py-1 rounded-lg text-xs font-semibold bg-[#22e1ff] text-[#062230] hover:opacity-90"
        >
          {playing ? '일시정지' : '재생'}
        </button>
      </div>

      {/* Overlay toggles */}
      <div className="flex flex-wrap gap-1.5">
        {OVERLAY_OPTIONS.map((opt) => (
          <button
            key={opt.key}
            type="button"
            onClick={() => toggleOverlay(opt.key)}
            className={`px-2.5 py-1 rounded-full text-[11px] border transition ${
              overlays[opt.key]
                ? 'bg-[#62d6a8]/15 border-[#62d6a8] text-[#62d6a8]'
                : 'bg-[#0e1626] border-[#1b2740] text-[#8f9bb3]'
            }`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* Konva Tactical Board */}
      <div className="relative flex justify-center overflow-hidden rounded-xl border border-[#1b2740] bg-[#03050c]">
        <Stage
          width={BOARD_W}
          height={BOARD_H}
          onClick={(e) => {
            if (e.target === e.target.getStage()) setPopover(null);
          }}
        >
          <Layer>
            {/* Background + Pitch */}
            <Rect x={0} y={0} width={BOARD_W} height={BOARD_H} fill={tokens.board.bg0} />
            <Rect x={PITCH_BOX.x} y={PITCH_BOX.y} width={PITCH_BOX.w} height={PITCH_BOX.h} fill={tokens.board.pitch} />
            {/* 12 horizontal stripes (SPEC 3.9) */}
            {Array.from({ length: 6 }).map((_, i) => (
              <Rect
                key={i}
                x={PITCH_BOX.x}
                y={PITCH_BOX.y + (PITCH_BOX.h / 12) * (i * 2)}
                width={PITCH_BOX.w}
                height={PITCH_BOX.h / 12}
                fill={tokens.board.stripe}
              />
            ))}

            {/* 18-zone ball dwell heatmap */}
            {heatmapBlock &&
              Object.entries(heatmapBlock).map(([zidStr, val]: [string, any]) => {
                const zid = Number(zidStr) - 1;
                const col = Math.floor(zid / 3); // 0..5 along length
                const row = zid % 3; // 0..2 along width
                const pct = Number(val?.pct ?? 0);
                if (pct <= 0) return null;
                const x0 = PITCH_BOX.x + (row / 3) * PITCH_BOX.w;
                const y0 = PITCH_BOX.y + (1 - (col + 1) / 6) * PITCH_BOX.h;
                return (
                  <Rect
                    key={zidStr}
                    x={x0}
                    y={y0}
                    width={PITCH_BOX.w / 3}
                    height={PITCH_BOX.h / 6}
                    fill={overlays.ball_heatmap_in ? tokens.cyan : tokens.pink}
                    opacity={Math.min(0.45, (pct / 40) * 0.45)}
                  />
                );
              })}

            {/* Pitch markings with mint glow */}
            <Group>
              <Rect
                x={PITCH_BOX.x}
                y={PITCH_BOX.y}
                width={PITCH_BOX.w}
                height={PITCH_BOX.h}
                stroke={tokens.mint}
                strokeWidth={1.6}
                shadowColor="rgba(98,214,168,0.55)"
                shadowBlur={9}
              />
              {/* Halfway line & center circle */}
              <Line
                points={[PITCH_BOX.x, PITCH_BOX.y + PITCH_BOX.h / 2, PITCH_BOX.x + PITCH_BOX.w, PITCH_BOX.y + PITCH_BOX.h / 2]}
                stroke={tokens.mint}
                strokeWidth={1.5}
              />
              <Circle
                x={PITCH_BOX.x + PITCH_BOX.w / 2}
                y={PITCH_BOX.y + PITCH_BOX.h / 2}
                radius={9.15 * M}
                stroke={tokens.mint}
                strokeWidth={1.5}
              />
              {/* Bottom (own) & top (opp) penalty boxes */}
              {[0, 1].map((end) => {
                const boxY = end === 0 ? PITCH_BOX.y + PITCH_BOX.h - 16.5 * M : PITCH_BOX.y;
                const gY = end === 0 ? PITCH_BOX.y + PITCH_BOX.h - 5.5 * M : PITCH_BOX.y;
                return (
                  <Group key={end}>
                    <Rect
                      x={PITCH_BOX.x + (34 - 20.16) * M}
                      y={boxY}
                      width={40.32 * M}
                      height={16.5 * M}
                      stroke={tokens.mint}
                      strokeWidth={1.4}
                    />
                    <Rect
                      x={PITCH_BOX.x + (34 - 9.16) * M}
                      y={gY}
                      width={18.32 * M}
                      height={5.5 * M}
                      stroke={tokens.mint}
                      strokeWidth={1.4}
                    />
                  </Group>
                );
              })}
            </Group>

            {/* Header & Footer */}
            <Text x={PITCH_BOX.x} y={24} text="TACTICAL BOARD" fill={tokens.dim} fontSize={11} letterSpacing={2.5} />
            <Text x={PITCH_BOX.x} y={44} text={formTitle} fill={tokens.text} fontSize={32} fontStyle="bold" />
            <Text
              x={PITCH_BOX.x}
              y={PITCH_BOX.y + PITCH_BOX.h + 18}
              width={PITCH_BOX.w}
              align="center"
              text="↑ 공격 방향"
              fill={tokens.dim}
              fontSize={12}
            />

            {/* Average formation overlay (in/out of possession) */}
            {(overlays.avg_formation_in || overlays.avg_formation_out) &&
              (teamMetrics?.roles ?? []).map((role: any) => {
                const pt = overlays.avg_formation_in ? role.in_poss : role.out_poss;
                if (!pt) return null;
                const bp = pitchToBoard(pt.x, pt.y, false);
                return (
                  <Group key={`avg-${role.slot}`}>
                    <Circle
                      x={bp.x}
                      y={bp.y}
                      radius={12}
                      stroke={selectedTeam === 'home' ? tokens.cyan : tokens.pink}
                      strokeWidth={1.5}
                      dash={[4, 3]}
                      opacity={0.7}
                    />
                    <Text x={bp.x - 14} y={bp.y + 14} width={28} align="center" text={role.position} fill={tokens.mint} fontSize={10} />
                  </Group>
                );
              })}

            {/* Line gap indicators */}
            {overlays.line_gaps && teamMetrics?.spacing?.in_possession?.defensive_line_height_m != null && (
              <Group>
                {(() => {
                  const dh = teamMetrics.spacing.in_possession.defensive_line_height_m;
                  const g23 = teamMetrics.spacing.in_possession.line_2_to_3_gap_m ?? 0;
                  const pDef = pitchToBoard(dh, 6, false);
                  const pMid = pitchToBoard(dh + g23, 6, false);
                  return (
                    <>
                      <Line
                        points={[PITCH_BOX.x, pDef.y, PITCH_BOX.x + PITCH_BOX.w, pDef.y]}
                        stroke={tokens.mint}
                        strokeWidth={1}
                        dash={[5, 4]}
                        opacity={0.45}
                      />
                      {g23 > 0 && (
                        <>
                          <Arrow points={[pDef.x, pDef.y, pMid.x, pMid.y]} stroke={tokens.mint} fill={tokens.mint} pointerLength={5} pointerWidth={5} />
                          <Text x={pDef.x + 6} y={(pDef.y + pMid.y) / 2 - 6} text={`${g23.toFixed(1)}m`} fill={tokens.mint} fontSize={10} />
                        </>
                      )}
                    </>
                  );
                })()}
              </Group>
            )}

            {/* Ball trail + Ball */}
            {ball && (
              <Group>
                {overlays.trails &&
                  ball.trail.map((pt, i) => {
                    if (i === 0) return null;
                    const a = pitchToBoard(ball.trail[i - 1].x, ball.trail[i - 1].y, flipHomeRtl);
                    const b = pitchToBoard(pt.x, pt.y, flipHomeRtl);
                    return (
                      <Line
                        key={`bt-${i}`}
                        points={[a.x, a.y, b.x, b.y]}
                        stroke="#ffffff"
                        strokeWidth={2}
                        opacity={(i / ball.trail.length) * 0.55}
                      />
                    );
                  })}
                {(() => {
                  const bp = pitchToBoard(ball.x, ball.y, flipHomeRtl);
                  return <Circle x={bp.x} y={bp.y} radius={5.5} fill="#ffffff" stroke="#062230" strokeWidth={1.5} shadowColor="#ffffff" shadowBlur={12} />;
                })()}
              </Group>
            )}

            {/* Player Markers */}
            {players.map((p) => {
              if (p.ghost && !overlays.visibility) return null;
              const bp = pitchToBoard(p.x, p.y, flipHomeRtl);
              const isHome = p.team === 'home';
              const col = isHome ? tokens.cyan : tokens.pink;
              const r = isHome ? 11 : 8.5;
              const meta = playerMetaByTrack.get(p.key);
              const slotPos = slotPosByTeam[p.team as 'home' | 'away']?.get(p.role_slot);
              const posAbbr = meta?.primary_position ?? slotPos ?? (p.cls === 'goalkeeper' ? 'GK' : '');

              let labelText = '';
              if (labelMode === 'number') {
                labelText = p.jersey_num > 0 ? String(p.jersey_num) : posAbbr;
              } else if (labelMode === 'position') {
                labelText = posAbbr || (p.jersey_num > 0 ? String(p.jersey_num) : '');
              } else {
                labelText = meta?.name || (p.jersey_num > 0 ? `#${p.jersey_num}` : posAbbr);
              }

              return (
                <Group
                  key={p.key}
                  x={bp.x}
                  y={bp.y}
                  opacity={p.alpha}
                  onClick={(e) => {
                    e.cancelBubble = true;
                    const stagePos = e.target.getStage()?.getPointerPosition() ?? { x: bp.x, y: bp.y };
                    if (posAbbr) {
                      setPopover({
                        x: stagePos.x,
                        y: stagePos.y,
                        position: posAbbr,
                        shares: meta?.position_shares,
                        label: meta?.label ?? `#${p.jersey_num > 0 ? p.jersey_num : '?'} ${posAbbr}`,
                      });
                    }
                  }}
                >
                  {p.ghost ? (
                    <Circle radius={r} stroke={col} strokeWidth={1.5} dash={[4, 3]} />
                  ) : (
                    <>
                      <Circle
                        radius={r}
                        fill={col}
                        shadowColor={col}
                        shadowBlur={10}
                        stroke={p.cls === 'goalkeeper' ? '#ffffff' : undefined}
                        strokeWidth={p.cls === 'goalkeeper' ? 2.5 : 0}
                      />
                      <Text
                        x={-r - 4}
                        y={-5}
                        width={(r + 4) * 2}
                        align="center"
                        text={labelText}
                        fill={tokens.board.homeText}
                        fontSize={isHome ? 9.5 : 8}
                        fontStyle="bold"
                      />
                      {overlays.position_labels && labelMode !== 'position' && posAbbr && (
                        <Text x={-16} y={r + 2} width={32} align="center" text={posAbbr} fill={tokens.bodyDim} fontSize={8.5} />
                      )}
                    </>
                  )}
                </Group>
              );
            })}
          </Layer>
        </Stage>

        {/* HTML Popover on Konva marker click (SPEC 8.4) */}
        {popover && (
          <div
            style={{ left: Math.min(popover.x + 12, BOARD_W - 190), top: Math.max(12, popover.y - 16) }}
            className="absolute z-50 px-3 py-2 rounded-xl bg-[#0a101c] border border-[#22e1ff] shadow-2xl text-xs"
          >
            <div className="flex items-center justify-between gap-3">
              <span className="font-bold text-[#22e1ff]">{popover.position}</span>
              <button type="button" onClick={() => setPopover(null)} className="text-[#8f9bb3] hover:text-white">
                ✕
              </button>
            </div>
            <div className="text-[#62d6a8] font-semibold mt-0.5">{getPositionKo(popover.position)}</div>
            <div className="text-[#c5cee0] text-[11px] mt-0.5">{popover.label}</div>
            {popover.shares && (
              <div className="text-[#8f9bb3] text-[11px] mt-1">
                {Object.entries(popover.shares)
                  .sort((a, b) => b[1] - a[1])
                  .slice(0, 3)
                  .map(([pos, val]) => `${pos} ${Math.round(val * 100)}%`)
                  .join(' / ')}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
