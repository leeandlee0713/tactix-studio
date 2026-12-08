import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Rect, Stage, Text } from 'react-konva';
import { getPositionKo } from '../data/positions';
import { useElementWidth } from '../hooks/useElementWidth';
import { BoardOverlay, LabelMode, TrackRow, useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

export type BoardOrientation = 'landscape' | 'portrait';

/** Portrait board (FCY style: own goal at the bottom, attack upwards). */
export const BOARD_W = 540;
export const BOARD_H = 790;
export const PITCH_BOX = { x: 66.5, y: 111, w: 407, h: 628.5 }; // 1080x1580 FCY scaled 0.5x

/** Landscape board: same view as a TV wide shot (far touchline at the top, home attacks right). */
export const BOARD_W_LANDSCAPE = 820;
export const BOARD_H_LANDSCAPE = 560;
export const PITCH_BOX_LANDSCAPE = { x: 40, y: 36, w: 740, h: 479.2 };

export function boardLayout(orientation: BoardOrientation) {
  return orientation === 'landscape'
    ? { W: BOARD_W_LANDSCAPE, H: BOARD_H_LANDSCAPE, box: PITCH_BOX_LANDSCAPE }
    : { W: BOARD_W, H: BOARD_H, box: PITCH_BOX };
}

/**
 * Map SPEC 105x68 metres (x = length, y = width, y = 0 far touchline) onto the board.
 * Portrait: own goal at the bottom, attack up. Landscape: as seen on TV, attack to the right.
 */
export function pitchToBoard(
  xM: number,
  yM: number,
  flipRtl = false,
  orientation: BoardOrientation = 'portrait',
): { x: number; y: number } {
  const xm = flipRtl ? 105 - xM : xM;
  const ym = flipRtl ? 68 - yM : yM;
  const cx = Math.max(0, Math.min(105, xm));
  const cy = Math.max(0, Math.min(68, ym));
  if (orientation === 'landscape') {
    const b = PITCH_BOX_LANDSCAPE;
    return { x: b.x + (cx / 105) * b.w, y: b.y + (cy / 68) * b.h };
  }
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

const OVERLAY_OPTIONS: Array<{ key: BoardOverlay; label: string; hint: string }> = [
  { key: 'trails', label: '공 이동 경로', hint: '최근 2초 동안 공이 지나간 길' },
  { key: 'position_labels', label: '포지션 이름', hint: '선수 아래에 포지션 약어 표시' },
  { key: 'line_gaps', label: '라인 간격', hint: '수비 라인 높이와 미드필드까지의 거리' },
  { key: 'avg_formation_in', label: '평균 위치 (공격)', hint: '공을 가졌을 때 선수별 평균 위치' },
  { key: 'avg_formation_out', label: '평균 위치 (수비)', hint: '공이 없을 때 선수별 평균 위치' },
  { key: 'ball_heatmap_in', label: '공 머문 곳 (공격)', hint: '공을 가졌을 때 공이 오래 머문 구역' },
  { key: 'ball_heatmap_out', label: '공 머문 곳 (수비)', hint: '상대가 공을 가졌을 때 공이 머문 구역' },
  { key: 'visibility', label: '잠깐 사라진 선수', hint: '화면 밖으로 나간 선수를 1초간 점선으로 표시' },
];

const LABEL_MODES: Array<{ mode: LabelMode; label: string }> = [
  { mode: 'number', label: '등번호' },
  { mode: 'position', label: '포지션' },
  { mode: 'name', label: '이름' },
];

const LINE = 'rgba(255,255,255,0.72)';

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
    boardOrientation,
    setCurrentTime,
    setLabelMode,
    toggleOverlay,
    setSelectedTeam,
    setBoardOrientation,
  } = useProjectStore();

  const [popover, setPopover] = useState<{
    x: number;
    y: number;
    position: string;
    shares?: Record<string, number>;
    label: string;
  } | null>(null);
  const [wrapRef, wrapWidth] = useElementWidth<HTMLDivElement>();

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
      setCurrentTime(next >= duration ? 0 : next);
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [playing, playbackRate, duration, setCurrentTime]);

  const orientation: BoardOrientation = boardOrientation;
  const { W, H, box } = boardLayout(orientation);
  const scale = wrapWidth > 0 ? Math.min(1.4, wrapWidth / W) : 1;

  const homeDir = projectState?.periods?.[0]?.home_attack_direction ?? 'ltr';
  const flipHomeRtl = homeDir === 'rtl';
  const P = (x: number, y: number, flip = false) => pitchToBoard(x, y, flip, orientation);
  const pts = (list: Array<[number, number]>) => list.flatMap(([x, y]) => {
    const p = P(x, y);
    return [p.x, p.y];
  });
  // Team-normalised metrics (each team attacking left -> right) shown in the board's frame
  const teamXY = (x: number, y: number) => (selectedTeam === 'away' ? P(105 - x, 68 - y) : P(x, y));

  const { players, ball } = useMemo(() => interpolateFrameTracks(tracks, currentTime), [tracks, currentTime]);

  const playerMetaByTrack = useMemo(() => {
    const map = new Map<string, any>();
    for (const tm of ['home', 'away'] as const) {
      for (const p of metrics?.teams?.[tm]?.player_avg_positions ?? []) {
        for (const tid of p.track_ids ?? []) map.set(`${tm}#${tid}`, p);
      }
    }
    return map;
  }, [metrics]);

  const slotPosByTeam = useMemo(() => {
    const out: Record<'home' | 'away', Map<number, string>> = { home: new Map(), away: new Map() };
    for (const tm of ['home', 'away'] as const) {
      for (const r of metrics?.teams?.[tm]?.roles ?? []) out[tm].set(r.slot, r.position);
    }
    return out;
  }, [metrics]);

  const teamMetrics = metrics?.teams?.[selectedTeam];
  const formTitle = teamMetrics?.formation?.overall?.string ?? teamMetrics?.formation?.in_possession?.string ?? null;
  const M = orientation === 'landscape' ? box.w / 105 : box.w / 68;
  const teamColor = selectedTeam === 'home' ? tokens.home : tokens.away;

  const heatmapBlock = overlays.ball_heatmap_in
    ? teamMetrics?.ball_zone_time?.in_possession?.zones18
    : overlays.ball_heatmap_out
    ? teamMetrics?.ball_zone_time?.out_of_possession_opponent_ball?.zones18
    : null;

  // Pitch markings in metres (both ends)
  const markings: Array<Array<[number, number]>> = [
    [[0, 0], [105, 0], [105, 68], [0, 68], [0, 0]],
    [[52.5, 0], [52.5, 68]],
  ];
  for (const [gx, s] of [[0, 1], [105, -1]] as const) {
    markings.push([[gx, 13.84], [gx + s * 16.5, 13.84], [gx + s * 16.5, 54.16], [gx, 54.16]]);
    markings.push([[gx, 24.84], [gx + s * 5.5, 24.84], [gx + s * 5.5, 43.16], [gx, 43.16]]);
    markings.push([[gx, 30.34], [gx - s * 1.6, 30.34], [gx - s * 1.6, 37.66], [gx, 37.66]]);
    // penalty arc outside the box
    const arc: Array<[number, number]> = [];
    const half = Math.acos(5.5 / 9.15);
    for (let k = 0; k <= 16; k++) {
      const a = -half + (2 * half * k) / 16;
      arc.push([gx + s * (11 + 9.15 * Math.cos(a)), 34 + 9.15 * Math.sin(a)]);
    }
    markings.push(arc);
  }
  const stripeCount = 12;

  return (
    <section className="panel flex flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
        <div className="flex items-baseline gap-3">
          <h2 className="text-[15px] font-semibold text-ink">전술판</h2>
          <span className="text-[13px] text-ink-2 tabular-nums">
            {formTitle ? `${selectedTeam === 'home' ? '홈' : '원정'} ${formTitle}` : '포메이션 계산 전'}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="seg" role="group" aria-label="팀 선택">
            {(['home', 'away'] as const).map((tm) => (
              <button key={tm} type="button" aria-pressed={selectedTeam === tm} onClick={() => setSelectedTeam(tm)} className="seg-btn">
                <span className="team-dot" style={{ background: tm === 'home' ? tokens.home : tokens.away }} />
                {tm === 'home' ? '홈' : '원정'}
              </button>
            ))}
          </div>
          <div className="seg" role="group" aria-label="전술판 방향">
            {(['landscape', 'portrait'] as const).map((o) => (
              <button key={o} type="button" aria-pressed={orientation === o} onClick={() => setBoardOrientation(o)} className="seg-btn">
                {o === 'landscape' ? '가로' : '세로'}
              </button>
            ))}
          </div>
        </div>
      </header>

      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
        <div className="seg" role="group" aria-label="선수 표시">
          {LABEL_MODES.map(({ mode, label }) => (
            <button key={mode} type="button" aria-pressed={labelMode === mode} onClick={() => setLabelMode(mode)} className="seg-btn">
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap gap-1 px-4 pt-2">
        {OVERLAY_OPTIONS.map((opt) => (
          <button
            key={opt.key}
            type="button"
            title={opt.hint}
            aria-pressed={overlays[opt.key]}
            onClick={() => toggleOverlay(opt.key)}
            className="chip"
          >
            {opt.label}
          </button>
        ))}
      </div>

      <div ref={wrapRef} className="relative m-4 overflow-hidden rounded-xl bg-[#0d1a12]">
        <Stage
          width={W * scale}
          height={H * scale}
          scaleX={scale}
          scaleY={scale}
          onClick={(e) => {
            if (e.target === e.target.getStage()) setPopover(null);
          }}
        >
          <Layer>
            <Rect x={0} y={0} width={W} height={H} fill={tokens.board.surround} />
            <Rect x={box.x} y={box.y} width={box.w} height={box.h} fill={tokens.board.grass} />
            {Array.from({ length: stripeCount / 2 }).map((_, i) => {
              const x0 = (105 / stripeCount) * (i * 2);
              const a = P(x0, 0);
              const b = P(x0 + 105 / stripeCount, 68);
              return (
                <Rect
                  key={i}
                  x={Math.min(a.x, b.x)}
                  y={Math.min(a.y, b.y)}
                  width={Math.abs(b.x - a.x)}
                  height={Math.abs(b.y - a.y)}
                  fill={tokens.board.stripe}
                />
              );
            })}

            {heatmapBlock &&
              Object.entries(heatmapBlock).map(([zidStr, val]: [string, any]) => {
                const zid = Number(zidStr) - 1;
                const col = Math.floor(zid / 3);
                const row = zid % 3;
                const pct = Number(val?.pct ?? 0);
                if (pct <= 0) return null;
                const a = teamXY((col * 105) / 6, (row * 68) / 3);
                const b = teamXY(((col + 1) * 105) / 6, ((row + 1) * 68) / 3);
                return (
                  <Group key={zidStr}>
                    <Rect
                      x={Math.min(a.x, b.x)}
                      y={Math.min(a.y, b.y)}
                      width={Math.abs(b.x - a.x)}
                      height={Math.abs(b.y - a.y)}
                      fill={overlays.ball_heatmap_in ? tokens.home : tokens.away}
                      opacity={Math.min(0.5, (pct / 35) * 0.5)}
                    />
                    <Text
                      x={Math.min(a.x, b.x)}
                      y={(a.y + b.y) / 2 - 6}
                      width={Math.abs(b.x - a.x)}
                      align="center"
                      text={`${Math.round(pct)}%`}
                      fill="rgba(255,255,255,0.8)"
                      fontSize={11}
                      fontFamily={tokens.font}
                    />
                  </Group>
                );
              })}

            {markings.map((m, i) => (
              <Line key={i} points={pts(m)} stroke={LINE} strokeWidth={1.4} lineJoin="round" />
            ))}
            {(() => {
              const c = P(52.5, 34);
              return (
                <>
                  <Circle x={c.x} y={c.y} radius={9.15 * M} stroke={LINE} strokeWidth={1.4} />
                  <Circle x={c.x} y={c.y} radius={2} fill={LINE} />
                </>
              );
            })()}

            {orientation === 'landscape' ? (
              <Text
                x={box.x}
                y={box.y + box.h + 14}
                width={box.w}
                align="center"
                text="홈 공격 방향 →"
                fill={tokens.muted}
                fontSize={12}
                fontFamily={tokens.font}
              />
            ) : (
              <Text
                x={box.x}
                y={box.y + box.h + 18}
                width={box.w}
                align="center"
                text="↑ 홈 공격 방향"
                fill={tokens.muted}
                fontSize={12}
                fontFamily={tokens.font}
              />
            )}

            {(overlays.avg_formation_in || overlays.avg_formation_out) &&
              (teamMetrics?.roles ?? []).map((role: any) => {
                const pt = overlays.avg_formation_in ? role.in_poss : role.out_poss;
                if (!pt) return null;
                const bp = teamXY(pt.x, pt.y);
                return (
                  <Group key={`avg-${role.slot}`}>
                    <Circle x={bp.x} y={bp.y} radius={12} stroke={teamColor} strokeWidth={1.5} dash={[4, 3]} opacity={0.85} />
                    <Text x={bp.x - 16} y={bp.y + 14} width={32} align="center" text={role.position} fill="rgba(255,255,255,0.85)" fontSize={10} fontFamily={tokens.font} />
                  </Group>
                );
              })}

            {overlays.line_gaps && teamMetrics?.spacing?.in_possession?.defensive_line_height_m != null && (() => {
              const dh = teamMetrics.spacing.in_possession.defensive_line_height_m;
              const g23 = teamMetrics.spacing.in_possession.line_2_to_3_gap_m ?? 0;
              const a0 = teamXY(dh, 0);
              const a1 = teamXY(dh, 68);
              const pDef = teamXY(dh, 8);
              const pMid = teamXY(dh + g23, 8);
              return (
                <Group>
                  <Line points={[a0.x, a0.y, a1.x, a1.y]} stroke={teamColor} strokeWidth={1} dash={[6, 4]} opacity={0.8} />
                  {g23 > 0 && (
                    <>
                      <Arrow points={[pDef.x, pDef.y, pMid.x, pMid.y]} stroke={teamColor} fill={teamColor} pointerLength={5} pointerWidth={5} strokeWidth={1.2} />
                      <Text
                        x={(pDef.x + pMid.x) / 2 + 6}
                        y={(pDef.y + pMid.y) / 2 - 14}
                        text={`${g23.toFixed(1)}m`}
                        fill="rgba(255,255,255,0.9)"
                        fontSize={11}
                        fontFamily={tokens.font}
                      />
                    </>
                  )}
                </Group>
              );
            })()}

            {ball && (
              <Group>
                {overlays.trails &&
                  ball.trail.map((pt, i) => {
                    if (i === 0) return null;
                    const a = P(ball.trail[i - 1].x, ball.trail[i - 1].y, flipHomeRtl);
                    const b = P(pt.x, pt.y, flipHomeRtl);
                    return <Line key={`bt-${i}`} points={[a.x, a.y, b.x, b.y]} stroke="#ffffff" strokeWidth={1.5} opacity={(i / ball.trail.length) * 0.6} />;
                  })}
                {(() => {
                  const bp = P(ball.x, ball.y, flipHomeRtl);
                  return <Circle x={bp.x} y={bp.y} radius={5} fill="#ffffff" stroke="#0b1510" strokeWidth={1.5} />;
                })()}
              </Group>
            )}

            {players.map((p) => {
              if (p.ghost && !overlays.visibility) return null;
              const bp = P(p.x, p.y, flipHomeRtl);
              const isHome = p.team === 'home';
              const col = isHome ? tokens.home : tokens.away;
              const r = orientation === 'landscape' ? 12.5 : 10.5;
              const meta = playerMetaByTrack.get(p.key);
              const slotPos = slotPosByTeam[p.team as 'home' | 'away']?.get(p.role_slot);
              const posAbbr = meta?.primary_position ?? slotPos ?? (p.cls === 'goalkeeper' ? 'GK' : '');

              let labelText = '';
              if (labelMode === 'number') labelText = p.jersey_num > 0 ? String(p.jersey_num) : posAbbr;
              else if (labelMode === 'position') labelText = posAbbr || (p.jersey_num > 0 ? String(p.jersey_num) : '');
              else labelText = meta?.name || (p.jersey_num > 0 ? `${p.jersey_num}` : '');
              const fontSize = (labelText.length > 2 ? 8.5 : 11) * (r / 12.5);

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
                        label: meta?.name || (p.jersey_num > 0 ? `등번호 ${p.jersey_num}` : `추적 번호 ${p.track_id}`),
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
                        stroke={p.cls === 'goalkeeper' ? '#ffffff' : 'rgba(0,0,0,0.35)'}
                        strokeWidth={p.cls === 'goalkeeper' ? 2 : 1}
                      />
                      <Text
                        x={-r - 4}
                        y={-fontSize / 2 + 0.5}
                        width={(r + 4) * 2}
                        align="center"
                        text={labelText}
                        fill={tokens.board.markerText}
                        fontSize={fontSize}
                        fontStyle="600"
                        fontFamily={tokens.font}
                      />
                      {overlays.position_labels && labelMode !== 'position' && posAbbr && labelText !== posAbbr && (
                        <Text x={-20} y={r + 3} width={40} align="center" text={posAbbr} fill="rgba(255,255,255,0.85)" fontSize={10.5} fontFamily={tokens.font} />
                      )}
                    </>
                  )}
                </Group>
              );
            })}
          </Layer>
        </Stage>

        {popover && (
          <div
            style={{ left: Math.min(popover.x + 12, W * scale - 200), top: Math.max(12, popover.y - 16) }}
            className="absolute z-50 w-48 rounded-lg border border-line bg-raised px-3 py-2 text-[13px] shadow-lg"
          >
            <div className="flex items-center justify-between gap-3">
              <span className="font-semibold text-ink">{popover.position}</span>
              <button type="button" aria-label="닫기" onClick={() => setPopover(null)} className="icon-btn -mr-1">
                ×
              </button>
            </div>
            <div className="text-ink">{getPositionKo(popover.position)}</div>
            <div className="mt-1 text-[12px] text-ink-2">{popover.label}</div>
            {popover.shares && (
              <div className="mt-1 text-[12px] text-muted tabular-nums">
                {Object.entries(popover.shares)
                  .sort((a, b) => b[1] - a[1])
                  .slice(0, 3)
                  .map(([pos, val]) => `${pos} ${Math.round(val * 100)}%`)
                  .join(' · ')}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
};
