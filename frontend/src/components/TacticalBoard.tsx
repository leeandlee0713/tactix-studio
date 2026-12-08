import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Rect, Stage, Text } from 'react-konva';
import { getPositionKo } from '../data/positions';
import { useElementWidth } from '../hooks/useElementWidth';
import { BoardOverlay, LabelMode, TrackRow, useProjectStore } from '../store/projectStore';
import { ballTrail, buildTrackIndex, passesInRange, sampleSeries, timelineValueAt } from '../engine/boardData';
import { PHASE_LABEL_KO, type Phase } from '../engine/phases';
import { flippedPeriods, useApplyPatch } from '../hooks/useApplyPatch';
import { ArrowUpDown } from 'lucide-react';
import { holdTime, observationCount, skipTarget, tacticalFrameAt } from '../engine/broadcastPlayback';
import { SHOT_LABEL_KO } from '../engine/broadcastTypes';
import { FORMATION_SLOTS } from '../engine/broadcastImpute';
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
  { key: 'opponent', label: '상대팀 함께 보기', hint: '두 팀을 한 판에 겹쳐 보기' },
  { key: 'trails', label: '공 이동 경로', hint: '최근 2초 동안 공이 지나간 길과 패스 궤적' },
  { key: 'line_gaps', label: '라인 간격', hint: '수비 라인 높이와 미드필드까지의 거리' },
  { key: 'ball_heatmap_in', label: '공격 시 볼 점유 히트맵', hint: '우리가 공을 가졌을 때 공이 머문 구역' },
  { key: 'ball_heatmap_out', label: '수비 시 상대 볼 위치 히트맵', hint: '상대가 공을 가졌을 때 공이 머문 구역' },
  { key: 'visibility', label: '화면 밖 선수 표시', hint: '화면 밖으로 나간 선수를 1초간 점선으로 표시' },
];

const LABEL_MODES: Array<{ mode: LabelMode; label: string }> = [
  { mode: 'number', label: '등번호' },
  { mode: 'position', label: '포지션' },
  { mode: 'name', label: '이름' },
];

const LINE = 'rgba(255,255,255,0.72)';
const TEAM_NAME = { home: '우리팀', away: '상대팀' } as const;

type Side = 'home' | 'away';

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
    boardMode,
    boardStructure,
    activeSequence,
    setCurrentTime,
    setLabelMode,
    toggleOverlay,
    setSelectedTeam,
    setBoardOrientation,
    setBoardStructure,
    playSequence,
    showBaseFormation,
    broadcast,
    showInferred,
    showFov,
    setBroadcastFlag,
  } = useProjectStore();
  const { apply, saving } = useApplyPatch();

  const [popover, setPopover] = useState<{ x: number; y: number; position: string; shares?: Record<string, number>; label: string } | null>(null);
  const [wrapRef, wrapWidth] = useElementWidth<HTMLDivElement>();

  // One clock for the video, the board and the timeline: requestAnimationFrame, so playback runs at the display rate
  const rafRef = useRef<number | null>(null);
  const lastNowRef = useRef<number>(0);
  useEffect(() => {
    if (!playing) {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      return;
    }
    lastNowRef.current = performance.now();
    const tick = (now: number) => {
      const dt = ((now - lastNowRef.current) / 1000) * playbackRate;
      lastNowRef.current = now;
      const st = useProjectStore.getState();
      let next = st.currentTime + dt;
      if (st.broadcast && st.skipNonTactical) next = skipTarget(st.broadcast.meta, next) ?? next;
      if (st.loopRange && next > st.loopRange[1]) setCurrentTime(st.loopRange[0]);
      else setCurrentTime(next >= duration ? 0 : next);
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
  const opp: Side = selectedTeam === 'home' ? 'away' : 'home';

  // The selected team always attacks up (portrait) or right (landscape). A right-to-left team is rotated 180 degrees.
  const periodNow =
    [...(projectState?.periods ?? [])].reverse().find((p: any) => p.start_sec != null && currentTime >= p.start_sec) ?? projectState?.periods?.[0];
  const homeDir = periodNow?.home_attack_direction ?? 'ltr';
  const selAttacksRtl = (homeDir === 'rtl') === (selectedTeam === 'home');
  const P = (x: number, y: number, flip = false) => pitchToBoard(x, y, flip, orientation);
  const R = (x: number, y: number) => P(x, y, selAttacksRtl); // raw pitch metres
  const pts = (list: Array<[number, number]>) =>
    list.flatMap(([x, y]) => {
      const p = P(x, y);
      return [p.x, p.y];
    });
  // team coordinates (that team attacks +x) of either side, in the selected team's frame
  const teamXY = (side: Side, x: number, y: number) => (side === selectedTeam ? P(x, y) : P(105 - x, 68 - y));

  const index = useMemo(() => buildTrackIndex(tracks), [tracks]);
  const timeline = metrics?.possession_timeline;
  const live = boardMode !== 'base';

  // ---- broadcast: hold the last tactical moment during close-ups / replays, camera view, observed vs inferred
  const hold = broadcast ? holdTime(broadcast.meta, currentTime) : { t: currentTime, held: null };
  const boardT = hold.t;
  const held = !!hold.held;
  const bFrame = broadcast ? tacticalFrameAt(broadcast.chunks[broadcast.active], boardT) : null;
  const obs = observationCount(bFrame);

  const metaByKey = useMemo(() => {
    const map = new Map<string, any>();
    for (const tm of ['home', 'away'] as const) {
      for (const p of metrics?.teams?.[tm]?.player_avg_positions ?? []) {
        for (const tid of p.track_ids ?? []) map.set(`${tm}#${tid}`, p);
      }
    }
    return map;
  }, [metrics]);
  const slotPosByTeam = useMemo(() => {
    const out: Record<Side, Map<number, string>> = { home: new Map(), away: new Map() };
    for (const tm of ['home', 'away'] as const) for (const r of metrics?.teams?.[tm]?.roles ?? []) out[tm].set(r.slot, r.position);
    return out;
  }, [metrics]);

  const teamMetrics = metrics?.teams?.[selectedTeam];
  const sequences: any[] = teamMetrics?.sequences ?? [];
  const teamColor = selectedTeam === 'home' ? tokens.home : tokens.away;
  const colorOf = (side: string) => (side === 'home' ? tokens.home : tokens.away);
  const M = orientation === 'landscape' ? box.w / 105 : box.w / 68;

  // ---- live / sequence frame ---------------------------------------------------------------
  const frame = useMemo(() => {
    if (!live) return null;
    const players = index.players
      .filter((s) => s.team === selectedTeam || overlays.opponent)
      .map((s) => {
        const p = sampleSeries(s, boardT);
        // holding through a close-up / replay: the last tactical position is a position, not a fading ghost
        return { s, p: p && held ? { ...p, ghost: false, alpha: 1 } : p };
      })
      .filter((m): m is { s: (typeof index.players)[number]; p: NonNullable<ReturnType<typeof sampleSeries>> } => !!m.p)
      .filter((m) => showInferred || !m.p.inferred);
    const ball = index.ball ? sampleSeries(index.ball, boardT, 0.8, 0.5) : null;
    const carrier = timelineValueAt<string>(timeline, 'ball_carrier_id', boardT);
    const phase = teamMetrics?.phases_per_frame
      ? timelineValueAt<Phase>({ t: timeline?.t, compressed: timeline?.compressed, v: teamMetrics.phases_per_frame }, 'v', boardT)
      : null;
    return { players, ball, carrier, phase, trail: overlays.trails ? ballTrail(index.ball, boardT) : [] };
  }, [live, index, boardT, selectedTeam, overlays.opponent, overlays.trails, timeline, teamMetrics, showInferred, held]);

  const passWindow = boardMode === 'sequence' ? -1 : Math.floor(currentTime);
  const passes = useMemo(() => {
    if (!live || !overlays.trails) return [];
    const seqMode = boardMode === 'sequence' && activeSequence;
    const t0 = seqMode ? activeSequence.t_start : passWindow - 4;
    const t1 = seqMode ? activeSequence.t_end : passWindow + 1;
    return passesInRange(timeline, index.ball, t0, t1).filter((p) => p.team === selectedTeam || overlays.opponent);
  }, [live, overlays.trails, overlays.opponent, boardMode, activeSequence, passWindow, timeline, index, selectedTeam]);

  // ---- settled formation (first screen) ------------------------------------------------------
  const settledKey = boardStructure === 'attack' ? 'attack' : 'defense';
  const oppKey = boardStructure === 'attack' ? 'defense' : 'attack';
  const ourShape = teamMetrics?.settled_formations?.[settledKey];
  const oppShape = metrics?.teams?.[opp]?.settled_formations?.[oppKey];

  const labelFor = (side: Side, key: string, isGk: boolean, roleSlot = -1, jersey = -1) => {
    const meta = metaByKey.get(key);
    // broadcast: the slot comes from the formation the imputer used, so every player has one position
    const bForm = broadcast?.meta.teams[side]?.formation;
    const slotPos = (bForm && roleSlot >= 0 ? FORMATION_SLOTS[bForm]?.[roleSlot]?.[0] : undefined) ?? slotPosByTeam[side]?.get(roleSlot);
    const posAbbr: string = (broadcast ? slotPos ?? meta?.primary_position : meta?.primary_position ?? slotPos) ?? (isGk ? 'GK' : '');
    const num = meta?.jersey_num ?? (jersey > 0 ? jersey : null);
    let text = '';
    if (labelMode === 'number') text = num ? String(num) : posAbbr;
    else if (labelMode === 'position') text = posAbbr || (num ? String(num) : '');
    else text = meta?.name || (num ? String(num) : posAbbr);
    return { text, posAbbr, meta, num };
  };

  const headerShape = !live
    ? ourShape?.shape
      ? `${boardStructure === 'attack' ? '공격 구조' : '수비 구조'} ${ourShape.shape}`
      : '안정 구간을 찾지 못했어요'
    : boardMode === 'sequence' && activeSequence
    ? activeSequence.label
    : broadcast
    ? `${Math.floor(boardT / 60)}분 장면`
    : '전체 장면';

  // Pitch markings in metres
  const markings: Array<Array<[number, number]>> = [
    [[0, 0], [105, 0], [105, 68], [0, 68], [0, 0]],
    [[52.5, 0], [52.5, 68]],
  ];
  for (const [gx, s] of [[0, 1], [105, -1]] as const) {
    markings.push([[gx, 13.84], [gx + s * 16.5, 13.84], [gx + s * 16.5, 54.16], [gx, 54.16]]);
    markings.push([[gx, 24.84], [gx + s * 5.5, 24.84], [gx + s * 5.5, 43.16], [gx, 43.16]]);
    markings.push([[gx, 30.34], [gx - s * 1.6, 30.34], [gx - s * 1.6, 37.66], [gx, 37.66]]);
    const arc: Array<[number, number]> = [];
    const half = Math.acos(5.5 / 9.15);
    for (let k = 0; k <= 16; k++) {
      const a = -half + (2 * half * k) / 16;
      arc.push([gx + s * (11 + 9.15 * Math.cos(a)), 34 + 9.15 * Math.sin(a)]);
    }
    markings.push(arc);
  }
  const stripeCount = 12;
  const heatmapBlock = overlays.ball_heatmap_in
    ? teamMetrics?.ball_zone_time?.in_possession?.zones18
    : overlays.ball_heatmap_out
    ? teamMetrics?.ball_zone_time?.out_of_possession_opponent_ball?.zones18
    : null;
  const r0 = orientation === 'landscape' ? 12.5 : 10.5;

  const marker = (opts: {
    key: string;
    side: Side;
    x: number;
    y: number;
    isGk: boolean;
    ghost?: boolean;
    alpha?: number;
    roleSlot?: number;
    jersey?: number;
    trackId?: number;
    carrier?: boolean;
    dim?: boolean;
    inferred?: boolean;
    confidence?: number;
  }) => {
    const col = colorOf(opts.side);
    const { text, posAbbr, meta, num } = labelFor(opts.side, opts.key, opts.isGk, opts.roleSlot, opts.jersey);
    const fontSize = (text.length > 2 ? 8.5 : 11) * (r0 / 12.5);
    return (
      <Group
        key={`${opts.side}-${opts.key}`}
        x={opts.x}
        y={opts.y}
        opacity={(opts.alpha ?? 1) * (opts.dim ? 0.55 : 1) * (opts.inferred ? 0.45 : 1)}
        onClick={(e) => {
          e.cancelBubble = true;
          const sp = e.target.getStage()?.getPointerPosition() ?? { x: opts.x, y: opts.y };
          if (posAbbr) {
            setPopover({
              x: sp.x,
              y: sp.y,
              position: posAbbr,
              shares: meta?.position_shares,
              label: meta?.name || (num ? `등번호 ${num}` : `인식 번호 ${opts.trackId ?? opts.key.split('#')[1]}`),
            });
          }
        }}
      >
        {opts.carrier && <Circle radius={r0 + 5} stroke="#ffffff" strokeWidth={2} />}
        {opts.ghost ? (
          <Circle radius={r0} stroke={col} strokeWidth={1.5} dash={[4, 3]} />
        ) : opts.inferred ? (
          <>
            <Circle radius={r0} fill={col} opacity={0.55} />
            <Circle radius={r0} stroke="#ffffff" strokeWidth={1.5} dash={[3, 2.5]} />
            <Text x={-r0 - 4} y={-fontSize / 2 + 0.5} width={(r0 + 4) * 2} align="center" text={text} fill="#ffffff" fontSize={fontSize} fontStyle="600" fontFamily={tokens.font} />
          </>
        ) : (
          <>
            <Circle radius={r0} fill={col} stroke={opts.isGk ? '#ffffff' : 'rgba(0,0,0,0.35)'} strokeWidth={opts.isGk ? 2 : 1} />
            <Text x={-r0 - 4} y={-fontSize / 2 + 0.5} width={(r0 + 4) * 2} align="center" text={text} fill={tokens.board.markerText} fontSize={fontSize} fontStyle="600" fontFamily={tokens.font} />
          </>
        )}
      </Group>
    );
  };

  return (
    <section className="panel flex flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
        <div className="flex min-w-0 items-baseline gap-3">
          <h2 className="panel-title">작전판</h2>
          <span className="truncate text-[13px] text-ink-2 tabular-nums">{headerShape}</span>
        </div>
        <div className="seg" role="group" aria-label="분석할 팀">
          {(['home', 'away'] as const).map((tm) => (
            <button
              key={tm}
              type="button"
              aria-pressed={selectedTeam === tm}
              onClick={() => {
                setSelectedTeam(tm);
                if (boardMode === 'sequence') showBaseFormation();
              }}
              className="seg-btn"
            >
              <span className="team-dot" style={{ background: colorOf(tm) }} />
              {TEAM_NAME[tm]}
            </button>
          ))}
        </div>
      </header>

      <nav className="flex flex-wrap items-center gap-1.5 px-4 pt-3" aria-label={`${TEAM_NAME[selectedTeam]} 장면`}>
        <button type="button" className="chip" aria-pressed={boardMode === 'base'} onClick={showBaseFormation}>
          기본 포메이션 보기
        </button>
        {sequences.length === 0 && <span className="px-1 text-[12px] text-muted">3초 넘게 이어진 장면이 아직 없어요</span>}
        {sequences.map((s) => (
          <button
            key={s.id}
            type="button"
            className="chip font-mono text-[12px] tabular-nums"
            aria-pressed={boardMode === 'sequence' && activeSequence?.id === s.id}
            onClick={() => playSequence(s)}
            title="이 장면을 반복 재생"
          >
            {s.label}
          </button>
        ))}
      </nav>

      <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          {!live && (
            <div className="seg" role="group" aria-label="구조">
              <button type="button" className="seg-btn" aria-pressed={boardStructure === 'attack'} onClick={() => setBoardStructure('attack')}>
                공격 구조
              </button>
              <button type="button" className="seg-btn" aria-pressed={boardStructure === 'defense'} onClick={() => setBoardStructure('defense')}>
                수비 구조
              </button>
            </div>
          )}
          <div className="seg" role="group" aria-label="선수 표시">
            {LABEL_MODES.map(({ mode, label }) => (
              <button key={mode} type="button" aria-pressed={labelMode === mode} onClick={() => setLabelMode(mode)} className="seg-btn">
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="seg" role="group" aria-label="작전판 방향">
            {(['portrait', 'landscape'] as const).map((o) => (
              <button key={o} type="button" aria-pressed={orientation === o} onClick={() => setBoardOrientation(o)} className="seg-btn">
                {o === 'landscape' ? '가로' : '세로'}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn-ghost btn-sm"
            disabled={!projectState || saving}
            onClick={() => apply({ periods: flippedPeriods(projectState) })}
            title="자동으로 정한 공격 방향이 틀렸을 때 눌러 주세요. 선택한 팀은 항상 위로 공격하게 그려요."
          >
            <ArrowUpDown size={16} strokeWidth={1.5} />
            공격 방향 반전 (↑ / ↓)
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-1 px-4 pt-2">
        {broadcast && (
          <>
            <button type="button" className="chip" aria-pressed={showFov} data-testid="toggle-fov" onClick={() => setBroadcastFlag('showFov', !showFov)} title="중계 카메라가 지금 비추는 범위를 사다리꼴로 표시">
              카메라 시야 표시
            </button>
            <button type="button" className="chip" aria-pressed={showInferred} data-testid="toggle-inferred" onClick={() => setBroadcastFlag('showInferred', !showInferred)} title="화면에 안 보이는 선수를 포메이션과 공 위치로 추정해 반투명 점선으로 표시">
              화면 밖 추론 선수 표시 {showInferred ? 'ON' : 'OFF'}
            </button>
          </>
        )}
        {OVERLAY_OPTIONS.filter((o) => !(broadcast && o.key === 'visibility')).map((opt) => (
          <button key={opt.key} type="button" title={opt.hint} aria-pressed={overlays[opt.key]} onClick={() => toggleOverlay(opt.key)} className="chip">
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
          <Layer listening={false}>
            <Rect x={0} y={0} width={W} height={H} fill={tokens.board.surround} />
            <Rect x={box.x} y={box.y} width={box.w} height={box.h} fill={tokens.board.grass} />
            {Array.from({ length: stripeCount / 2 }).map((_, i) => {
              const x0 = (105 / stripeCount) * (i * 2);
              const a = P(x0, 0);
              const b = P(x0 + 105 / stripeCount, 68);
              return <Rect key={i} x={Math.min(a.x, b.x)} y={Math.min(a.y, b.y)} width={Math.abs(b.x - a.x)} height={Math.abs(b.y - a.y)} fill={tokens.board.stripe} />;
            })}
            {heatmapBlock &&
              Object.entries(heatmapBlock).map(([zidStr, val]: [string, any]) => {
                const zid = Number(zidStr) - 1;
                const col = Math.floor(zid / 3);
                const row = zid % 3;
                const pct = Number(val?.pct ?? 0);
                if (pct <= 0) return null;
                const a = teamXY(selectedTeam, (col * 105) / 6, (row * 68) / 3);
                const b = teamXY(selectedTeam, ((col + 1) * 105) / 6, ((row + 1) * 68) / 3);
                return (
                  <Group key={zidStr}>
                    <Rect x={Math.min(a.x, b.x)} y={Math.min(a.y, b.y)} width={Math.abs(b.x - a.x)} height={Math.abs(b.y - a.y)} fill={overlays.ball_heatmap_in ? tokens.home : tokens.away} opacity={Math.min(0.5, (pct / 35) * 0.5)} />
                    <Text x={Math.min(a.x, b.x)} y={(a.y + b.y) / 2 - 6} width={Math.abs(b.x - a.x)} align="center" text={`${Math.round(pct)}%`} fill="rgba(255,255,255,0.8)" fontSize={11} fontFamily={tokens.font} />
                  </Group>
                );
              })}
            {markings.map((m, i) => (
              <Line key={i} points={pts(m)} stroke={LINE} strokeWidth={1.4} lineJoin="round" />
            ))}
            {broadcast && showFov && live && bFrame?.fov_polygon && (
              <Line
                points={bFrame.fov_polygon.flatMap(([x, y]) => {
                  const q = R(x, y);
                  return [q.x, q.y];
                })}
                closed
                fill="rgba(255,255,255,0.07)"
                stroke="rgba(255,255,255,0.55)"
                strokeWidth={1.2}
                dash={[6, 4]}
              />
            )}
            {(() => {
              const c = P(52.5, 34);
              return (
                <>
                  <Circle x={c.x} y={c.y} radius={9.15 * M} stroke={LINE} strokeWidth={1.4} />
                  <Circle x={c.x} y={c.y} radius={2} fill={LINE} />
                </>
              );
            })()}
            <Text
              x={box.x}
              y={box.y + box.h + (orientation === 'landscape' ? 14 : 18)}
              width={box.w}
              align="center"
              text={orientation === 'landscape' ? `${TEAM_NAME[selectedTeam]} 공격 방향 →` : `↑ ${TEAM_NAME[selectedTeam]} 공격 방향`}
              fill={tokens.muted}
              fontSize={12}
              fontFamily={tokens.font}
            />
            {live && frame?.phase && frame.phase !== 'dead_ball' && (
              <Text
                x={box.x}
                y={orientation === 'landscape' ? 12 : box.y - 30}
                width={box.w}
                align="center"
                text={`${TEAM_NAME[selectedTeam]} ${PHASE_LABEL_KO[frame.phase as Exclude<Phase, 'dead_ball'>]}`}
                fill={tokens.ink2}
                fontSize={12}
                fontFamily={tokens.font}
              />
            )}

            {overlays.line_gaps &&
              teamMetrics?.spacing?.[boardStructure === 'attack' ? 'in_possession' : 'out_of_possession']?.defensive_line_height_m != null &&
              (() => {
                const sp = teamMetrics.spacing[boardStructure === 'attack' ? 'in_possession' : 'out_of_possession'];
                const dh = sp.defensive_line_height_m;
                const g = sp.line_1_to_2_gap_m ?? 0;
                const a0 = P(dh, 0);
                const a1 = P(dh, 68);
                const pDef = P(dh, 6);
                const pMid = P(dh + g, 6);
                return (
                  <Group>
                    <Line points={[a0.x, a0.y, a1.x, a1.y]} stroke={teamColor} strokeWidth={1} dash={[6, 4]} opacity={0.8} />
                    {g > 0 && (
                      <>
                        <Arrow points={[pDef.x, pDef.y, pMid.x, pMid.y]} stroke={teamColor} fill={teamColor} pointerLength={5} pointerWidth={5} strokeWidth={1.2} />
                        <Text x={(pDef.x + pMid.x) / 2 + 6} y={(pDef.y + pMid.y) / 2 - 14} text={`${g.toFixed(1)}m`} fill="rgba(255,255,255,0.9)" fontSize={11} fontFamily={tokens.font} />
                      </>
                    )}
                  </Group>
                );
              })()}

            {live &&
              passes
                .filter((p) => p.t_release <= currentTime)
                .map((p, i) => {
                  const done = p.t_receive <= currentTime;
                  const a = R(p.x0, p.y0);
                  let b = R(p.x1, p.y1);
                  if (!done) {
                    const u = (currentTime - p.t_release) / Math.max(0.05, p.t_receive - p.t_release);
                    b = { x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u };
                  }
                  const age = currentTime - p.t_receive;
                  const op = boardMode === 'sequence' ? Math.max(0.35, 0.9 - Math.max(0, age) * 0.06) : Math.max(0, 0.9 - Math.max(0, age) * 0.22);
                  if (op <= 0) return null;
                  return (
                    <Arrow
                      key={`pass-${i}`}
                      points={[a.x, a.y, b.x, b.y]}
                      stroke={colorOf(p.team)}
                      fill={colorOf(p.team)}
                      strokeWidth={1.6}
                      dash={[3, 4]}
                      pointerLength={done ? 6 : 0}
                      pointerWidth={done ? 6 : 0}
                      opacity={op}
                    />
                  );
                })}
            {live && frame && frame.trail.length > 1 && (
              <Line
                points={frame.trail.flatMap(([x, y]) => {
                  const p = R(x, y);
                  return [p.x, p.y];
                })}
                stroke="#ffffff"
                strokeWidth={1.4}
                opacity={0.35}
                lineCap="round"
                lineJoin="round"
              />
            )}
          </Layer>

          <Layer>
            {!live && (
              <>
                {overlays.opponent &&
                  (oppShape?.players ?? []).map((p: any) => {
                    const b = teamXY(opp, p.x, p.y);
                    return marker({ key: p.key, side: opp, x: b.x, y: b.y, isGk: p.is_gk, dim: true });
                  })}
                {(ourShape?.players ?? []).map((p: any) => {
                  const b = teamXY(selectedTeam, p.x, p.y);
                  return marker({ key: p.key, side: selectedTeam, x: b.x, y: b.y, isGk: p.is_gk });
                })}
              </>
            )}
            {live &&
              frame?.players.map(({ s, p }) => {
                if (p.ghost && !overlays.visibility) return null;
                const b = R(p.x, p.y);
                return marker({
                  key: s.key,
                  side: s.team as Side,
                  x: b.x,
                  y: b.y,
                  isGk: s.cls === 'goalkeeper',
                  ghost: p.ghost,
                  alpha: p.alpha,
                  roleSlot: s.role_slot,
                  jersey: s.jersey_num,
                  trackId: s.track_id,
                  carrier: frame.carrier === s.key,
                  dim: s.team !== selectedTeam,
                  inferred: p.inferred,
                  confidence: p.confidence,
                });
              })}
            {live &&
              frame?.ball &&
              (() => {
                const b = R(frame.ball.x, frame.ball.y);
                return <Circle x={b.x} y={b.y} radius={5} fill="#ffffff" stroke="#0b1510" strokeWidth={1.5} listening={false} />;
              })()}
          </Layer>
        </Stage>

        {broadcast && live && (
          <div className="pointer-events-none absolute left-3 top-3 flex flex-col items-start gap-1.5">
            {hold.held && (
              <div data-testid="hold-badge" className="rounded-md bg-black/70 px-2 py-1 text-[12px] text-ink">
                {SHOT_LABEL_KO[hold.held.shot_type]} 구간 — 직전 전술 위치 유지
              </div>
            )}
            {bFrame && (
              <div data-testid="board-obs-badge" className="rounded-md bg-black/55 px-2 py-1 text-[12px] text-ink-2 tabular-nums">
                관측 {obs.observed}명 · 추론 {obs.inferred}명
                {bFrame.homography_confidence < 0.5 ? ' · 화면 정합 낮음' : ''}
              </div>
            )}
            {broadcast.loading != null && <div className="rounded-md bg-black/55 px-2 py-1 text-[12px] text-muted">구간 불러오는 중</div>}
          </div>
        )}
        {!live && ourShape && (
          <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-black/55 px-2 py-1 text-[12px] text-ink-2 tabular-nums">
            {ourShape.fallback ? '안정 구간이 짧아 가장 정돈된 장면 30%로 계산' : `정돈된 장면 ${ourShape.seconds_used ?? '–'}초 기준`}
          </div>
        )}

        {popover && (
          <div style={{ left: Math.min(popover.x + 12, W * scale - 200), top: Math.max(12, popover.y - 16) }} className="absolute z-50 w-48 rounded-lg border border-line bg-raised px-3 py-2 text-[13px] shadow-lg">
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
