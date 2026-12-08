import { Circle as CircleIcon, Download, Focus, Hexagon, MoveUpRight, Spline, Type, Waypoints } from 'lucide-react';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Shape, Stage, Text } from 'react-konva';
import { api } from '../api/client';
import { pitchPolylines } from '../data/landmarks';
import { exportTelestrationInBrowser } from '../engine/browserExport';
import { frameMetaAt, invert3x3, projectPoint } from '../engine/homography';
import { useElementWidth } from '../hooks/useElementWidth';
import { useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

type Tool = 'ring' | 'arrow' | 'curve' | 'link' | 'zone' | 'spotlight' | 'pitch_text';

const TOOLS: Array<{ id: Tool; label: string; hint: string; icon: React.ReactNode }> = [
  { id: 'ring', label: '원', hint: '클릭한 자리에 원', icon: <CircleIcon size={16} strokeWidth={1.5} /> },
  { id: 'arrow', label: '화살표', hint: '시작점과 끝점을 차례로 클릭', icon: <MoveUpRight size={16} strokeWidth={1.5} /> },
  { id: 'curve', label: '곡선 화살표', hint: '시작점과 끝점을 차례로 클릭', icon: <Spline size={16} strokeWidth={1.5} /> },
  { id: 'link', label: '선수 연결선', hint: '선수를 차례로 클릭하고 완료. 선이 선수를 따라 움직여요', icon: <Waypoints size={16} strokeWidth={1.5} /> },
  { id: 'zone', label: '영역', hint: '선수 3명 이상을 클릭하고 완료. 다각형이 선수를 따라 움직여요', icon: <Hexagon size={16} strokeWidth={1.5} /> },
  { id: 'spotlight', label: '스포트라이트', hint: '클릭한 자리만 밝게', icon: <Focus size={16} strokeWidth={1.5} /> },
  { id: 'pitch_text', label: '글자', hint: '클릭한 자리에 글자', icon: <Type size={16} strokeWidth={1.5} /> },
];

/** Quadratic curve between two pitch points, bent to the left of the direction of travel. */
function curvePoints(a: { x: number; y: number }, b: { x: number; y: number }, bend = 0.28, n = 14) {
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const cx = mx - dy * bend;
  const cy = my + dx * bend;
  const out: Array<{ x: number; y: number }> = [];
  for (let i = 0; i <= n; i++) {
    const u = i / n;
    out.push({
      x: Number(((1 - u) ** 2 * a.x + 2 * (1 - u) * u * cx + u * u * b.x).toFixed(2)),
      y: Number(((1 - u) ** 2 * a.y + 2 * (1 - u) * u * cy + u * u * b.y).toFixed(2)),
    });
  }
  return out;
}

const POLYLINES = pitchPolylines(1.5);

/** #rrggbb + alpha -> rgba() */
function hexA(hex: string, a: number) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

export const VideoWorkspace: React.FC = () => {
  const {
    jobId,
    jobStatus,
    backendUrl,
    localVideoUrl,
    projectState,
    tracks,
    framesMeta,
    currentTime,
    videoTimeScale,
    duration,
    playing,
    playbackRate,
    freezeFrame,
    calibPicking,
    calibPoints,
    addCalibPoint,
    addTelestrationLayer,
    removeTelestrationLayer,
  } = useProjectStore();
  const videoRef = useRef<HTMLVideoElement>(null);
  const [tool, setTool] = useState<Tool>('ring');
  const [showOverlay, setShowOverlay] = useState(true);
  const [textInput, setTextInput] = useState('하프스페이스 침투');
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [exportUrl, setExportUrl] = useState<string | null>(null);
  const [exportName, setExportName] = useState<string>('tactix_drawing.webm');
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  /** Clicks collected for multi-click tools: pitch points (arrows) or players (links, zones). */
  const [pending, setPending] = useState<{ points: Array<{ x: number; y: number }>; tracks: number[] }>({ points: [], tracks: [] });
  const [boxRef, boxW] = useElementWidth<HTMLDivElement>();

  const layers = projectState?.telestration_layers ?? [];
  const activeLayers = useMemo(
    () => layers.filter((l: any) => l.t_start <= currentTime && currentTime <= l.t_end),
    [layers, currentTime],
  );

  // Keep the <video> on the shared clock
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    // a YouTube capture recorded at 2x runs at half the match time (videoTimeScale 0.5)
    const vt = currentTime * videoTimeScale;
    if (Math.abs(v.currentTime - vt) > 0.25 * videoTimeScale) v.currentTime = vt;
    v.playbackRate = playbackRate * videoTimeScale;
    if (playing && !freezeFrame) v.play().catch(() => {});
    else v.pause();
  }, [currentTime, playing, playbackRate, freezeFrame, videoTimeScale]);

  // The server can only stream the video once the job has finished downloading it
  const videoReady = !jobStatus || ['done', 'needs_calibration'].includes(jobStatus.stage);
  const videoSrc =
    localVideoUrl ||
    (backendUrl && jobId && videoReady && projectState?.source?.type !== 'dataset'
      ? `${backendUrl}/api/jobs/${jobId}/video`
      : null);

  // Stage geometry: 16:9 box, video drawn with object-contain
  const stageW = Math.max(1, boxW);
  const stageH = Math.round((stageW * 9) / 16);
  const vw = natural?.w ?? projectState?.source?.fingerprint?.width ?? 1280;
  const vh = natural?.h ?? projectState?.source?.fingerprint?.height ?? 720;
  const fit = Math.min(stageW / vw, stageH / vh);
  const offX = (stageW - vw * fit) / 2;
  const offY = (stageH - vh * fit) / 2;
  const toStage = (u: number, v: number) => ({ x: offX + u * fit, y: offY + v * fit });
  const toVideo = (sx: number, sy: number): [number, number] => [(sx - offX) / fit, (sy - offY) / fit];

  // Camera mapping at the current moment (video pixel <-> pitch metres)
  const frame = useMemo(() => (videoSrc ? frameMetaAt(framesMeta, currentTime) : undefined), [framesMeta, currentTime, videoSrc]);
  const H = frame && !frame.scene_cut && frame.homography_quality > 0.3 ? frame.H : null;
  const Hinv = useMemo(() => (H ? invert3x3(H) : null), [H]);
  const pitchToStage = (x: number, y: number) => {
    if (Hinv) {
      const [u, v] = projectPoint(Hinv, x, y);
      return toStage(u, v);
    }
    return { x: (x / 105) * stageW, y: (y / 68) * stageH };
  };
  const stageToPitch = (sx: number, sy: number): [number, number] => {
    if (H) {
      const [u, v] = toVideo(sx, sy);
      const [x, y] = projectPoint(H, u, v);
      return [Number(x.toFixed(2)), Number(y.toFixed(2))];
    }
    return [Number(((sx / stageW) * 105).toFixed(2)), Number(((sy / stageH) * 68).toFixed(2))];
  };

  const pitchLines = useMemo(() => {
    if (!Hinv || !showOverlay) return [];
    const out: number[][] = [];
    for (const pl of POLYLINES) {
      let cur: number[] = [];
      for (const [x, y] of pl) {
        const [u, v] = projectPoint(Hinv, x, y);
        const inside = u > -vw * 0.5 && u < vw * 1.5 && v > -vh * 0.5 && v < vh * 1.5;
        if (!inside) {
          if (cur.length >= 4) out.push(cur);
          cur = [];
          continue;
        }
        cur.push(offX + u * fit, offY + v * fit);
      }
      if (cur.length >= 4) out.push(cur);
    }
    return out;
  }, [Hinv, showOverlay, vw, vh, offX, offY, fit]);

  // people at the current moment (for the overlay and for picking players)
  const nowRows = useMemo(() => {
    if (!tracks.length) return [];
    let bestT = Infinity;
    for (const r of tracks) if (Math.abs(r.t - currentTime) < Math.abs(bestT - currentTime)) bestT = r.t;
    if (Math.abs(bestT - currentTime) > 0.3) return [];
    return tracks.filter((r) => r.t === bestT && r.cls !== 'ball' && r.team !== 'none');
  }, [tracks, currentTime]);
  /** Where a person stands on the stage now: the detected foot point on video, else the projected pitch position. */
  const personOnStage = (r: { px_x: number; px_y: number; x: number; y: number }) =>
    videoSrc && frame && !frame.scene_cut ? toStage(r.px_x, r.px_y) : pitchToStage(r.x, r.y);

  const feet = useMemo(() => {
    if (!showOverlay || !videoSrc || !tracks.length) return [];
    let bestT = Infinity;
    for (const r of tracks) if (Math.abs(r.t - currentTime) < Math.abs(bestT - currentTime)) bestT = r.t;
    if (Math.abs(bestT - currentTime) > 0.3) return [];
    return tracks.filter((r) => r.t === bestT && r.cls !== 'ball');
  }, [tracks, currentTime, showOverlay, videoSrc]);

  const finishPending = (tl: Tool = tool) => {
    if (!projectState) return;
    const id = `layer-${Date.now()}`;
    const t_start = Math.max(0, currentTime - 1);
    const t_end = currentTime + 6;
    if ((tl === 'link' && pending.tracks.length >= 2) || (tl === 'zone' && pending.tracks.length >= 3)) {
      addTelestrationLayer({
        id,
        type: tl === 'link' ? 'block_line' : 'polygon',
        t_start,
        t_end,
        target: { track_ids: pending.tracks },
        points: pending.points,
        style: tl === 'link' ? { color: tokens.accent, width: 2.5 } : { color: tokens.accent, width: 2, opacity: 0.22 },
      });
    }
    setPending({ points: [], tracks: [] });
  };

  const handleStageClick = (e: any) => {
    const pos = e.target.getStage()?.getPointerPosition();
    if (!pos) return;
    if (calibPicking) {
      const [u, v] = toVideo(pos.x, pos.y);
      addCalibPoint({ id: calibPicking.id, name: calibPicking.name, pitch: [calibPicking.x, calibPicking.y], img: [Math.round(u), Math.round(v)] });
      return;
    }
    if (!projectState) return;
    const [xM, yM] = stageToPitch(pos.x, pos.y);
    const id = `layer-${Date.now()}`;
    const t_start = Math.max(0, currentTime - 1);
    const t_end = currentTime + 4;
    if (tool === 'ring') {
      addTelestrationLayer({ id, type: 'ring', t_start, t_end, anchor: { x: xM, y: yM }, style: { color: tokens.home, width: 3, radius_m: 2.2 } });
    } else if (tool === 'spotlight') {
      addTelestrationLayer({ id, type: 'spotlight', t_start, t_end, anchor: { x: xM, y: yM }, style: { color: '#ffffff', width: 2, radius_m: 4, opacity: 0.55 } });
    } else if (tool === 'pitch_text') {
      addTelestrationLayer({ id, type: 'pitch_text', t_start, t_end, anchor: { x: xM, y: yM }, text: textInput || '메모', style: { color: '#ffffff' } });
    } else if (tool === 'arrow' || tool === 'curve') {
      if (!pending.points.length) {
        setPending({ points: [{ x: xM, y: yM }], tracks: [] });
        return;
      }
      const a = pending.points[0];
      const b = { x: xM, y: yM };
      addTelestrationLayer({
        id,
        type: 'arrow',
        t_start,
        t_end,
        points: tool === 'curve' ? curvePoints(a, b) : [a, b],
        style: { color: tokens.away, width: 3 },
      });
      setPending({ points: [], tracks: [] });
    } else if (tool === 'link' || tool === 'zone') {
      // nearest player to the click (within 30 px)
      let best: any = null;
      let bestD = 30;
      for (const r of nowRows) {
        const p = personOnStage(r);
        const d = Math.hypot(p.x - pos.x, p.y - pos.y);
        if (d < bestD) {
          bestD = d;
          best = r;
        }
      }
      if (!best || pending.tracks.includes(best.track_id)) return;
      setPending((pd) => ({ points: [...pd.points, { x: Number(best.x.toFixed(2)), y: Number(best.y.toFixed(2)) }], tracks: [...pd.tracks, best.track_id] }));
    }
  };

  const handleExport = async () => {
    if (!projectState) return;
    setExportMsg('영상 만드는 중');
    setExportUrl(null);
    try {
      if (backendUrl && jobId) {
        const res = await api.exportVideo(jobId, layers);
        setExportMsg(`완료 · ${res.frames_written}프레임`);
        setExportUrl(`${backendUrl}${res.download_url}`);
        setExportName('tactix_drawing.mp4');
      } else {
        const res = await exportTelestrationInBrowser({
          layers,
          durationSec: Math.min(duration, 20),
          videoUrl: localVideoUrl,
          frames: framesMeta,
          onProgress: (p) => setExportMsg(`영상 만드는 중 ${Math.round(p * 100)}%`),
        });
        setExportMsg('완료');
        setExportUrl(URL.createObjectURL(res.blob));
        setExportName(res.filename);
      }
    } catch (err: any) {
      setExportMsg(`만들지 못했어요: ${err.message}`);
    }
  };

  const layerName = (l: any) =>
    l.type === 'ring'
      ? '원'
      : l.type === 'pitch_text'
      ? '글자'
      : l.type === 'arrow'
      ? l.points?.length > 2
        ? '곡선 화살표'
        : '화살표'
      : l.type === 'spotlight'
      ? '스포트라이트'
      : l.type === 'block_line'
      ? '선수 연결선'
      : l.type === 'polygon'
      ? '영역'
      : '선';
  /** Stage points of a layer that follows players (falls back to where they stood when it was drawn). */
  const followPoints = (l: any): Array<{ x: number; y: number }> => {
    const ids: number[] = l.target?.track_ids ?? [];
    if (!ids.length) return (l.points ?? []).map((p: any) => pitchToStage(p.x, p.y));
    return ids.map((tid, i) => {
      const r = nowRows.find((q) => q.track_id === tid);
      if (r) return personOnStage(r);
      const p = l.points?.[i];
      return p ? pitchToStage(p.x, p.y) : { x: NaN, y: NaN };
    }).filter((p) => Number.isFinite(p.x));
  };

  return (
    <section className="panel flex flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
        <div className="flex items-baseline gap-3">
          <h2 className="panel-title">영상</h2>
          <span className="text-[13px] text-ink-2">
            {calibPicking
              ? `영상에서 ‘${calibPicking.name}’을 클릭하세요`
              : pending.tracks.length || pending.points.length
              ? TOOLS.find((t) => t.id === tool)?.hint
              : '화면을 클릭해 도형이나 텍스트를 추가하세요'}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {videoSrc && framesMeta.length > 0 && (
            <button type="button" className="chip" aria-pressed={showOverlay} onClick={() => setShowOverlay((v) => !v)} title="인식한 경기장 선과 선수 위치를 영상 위에 겹쳐 보기">
              분석 겹쳐 보기
            </button>
          )}
          <div className="seg" role="group" aria-label="그리기 도구">
            {TOOLS.map((t) => (
              <button
                key={t.id}
                type="button"
                aria-pressed={tool === t.id}
                onClick={() => {
                  setTool(t.id);
                  setPending({ points: [], tracks: [] });
                }}
                className="seg-btn"
                title={`${t.label}: ${t.hint}`}
                aria-label={t.label}
              >
                {t.icon}
              </button>
            ))}
          </div>
        </div>
      </header>

      {tool === 'pitch_text' && (
        <div className="px-4 pt-3">
          <input value={textInput} onChange={(e) => setTextInput(e.target.value)} placeholder="넣을 글자" className="field w-full" />
        </div>
      )}
      {(tool === 'link' || tool === 'zone') && (
        <div className="flex items-center gap-3 px-4 pt-3 text-[13px] text-ink-2">
          <span className="tabular-nums">선수 {pending.tracks.length}명 선택</span>
          <button
            type="button"
            className="btn-secondary btn-sm"
            disabled={pending.tracks.length < (tool === 'zone' ? 3 : 2)}
            onClick={() => finishPending()}
          >
            완료
          </button>
          {pending.tracks.length > 0 && (
            <button type="button" className="btn-ghost btn-sm" onClick={() => setPending({ points: [], tracks: [] })}>
              다시 고르기
            </button>
          )}
        </div>
      )}

      <div ref={boxRef} className="relative mx-4 mt-3 overflow-hidden rounded-xl bg-sunk" style={{ height: stageH || undefined, aspectRatio: stageH ? undefined : '16 / 9' }}>
        {videoSrc ? (
          <video
            key={videoSrc}
            ref={videoRef}
            src={videoSrc}
            className="absolute inset-0 h-full w-full object-contain"
            muted
            playsInline
            onLoadedMetadata={(e) => setNatural({ w: e.currentTarget.videoWidth, h: e.currentTarget.videoHeight })}
          />
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 px-8 text-center">
            <p className="text-[14px] text-ink-2">경기 영상을 올리면 여기서 재생돼요</p>
            <p className="text-[13px] text-muted">중계 화면처럼 경기장을 넓게 비춘 영상이 가장 잘 분석돼요</p>
          </div>
        )}
        <div className={`absolute inset-0 ${calibPicking ? 'cursor-crosshair' : 'cursor-pointer'}`}>
          <Stage width={stageW} height={stageH} onClick={handleStageClick}>
            <Layer>
              {pitchLines.map((pts, i) => (
                <Line key={`pl-${i}`} points={pts} stroke="rgba(98,214,168,0.9)" strokeWidth={1.5} dash={[6, 4]} listening={false} />
              ))}
              {feet.map((r) => {
                const p = toStage(r.px_x, r.px_y);
                const col = r.team === 'home' ? tokens.home : r.team === 'away' ? tokens.away : '#f5d547';
                return <Circle key={`ft-${r.track_id}`} x={p.x} y={p.y} radius={7} scaleY={0.45} stroke={col} strokeWidth={2.4} listening={false} />;
              })}
              {calibPoints.map((cp) => {
                const p = toStage(cp.img[0], cp.img[1]);
                return (
                  <Group key={`cp-${cp.id}`} listening={false}>
                    <Line points={[p.x - 8, p.y, p.x + 8, p.y]} stroke={tokens.accent} strokeWidth={1.5} />
                    <Line points={[p.x, p.y - 8, p.x, p.y + 8]} stroke={tokens.accent} strokeWidth={1.5} />
                  </Group>
                );
              })}
              {pending.points.length > 0 &&
                (tool === 'arrow' || tool === 'curve') &&
                (() => {
                  const p = pitchToStage(pending.points[0].x, pending.points[0].y);
                  return <Circle x={p.x} y={p.y} radius={5} stroke={tokens.away} strokeWidth={2} listening={false} />;
                })()}
              {pending.tracks.length > 0 &&
                (() => {
                  const ps = followPoints({ target: { track_ids: pending.tracks }, points: pending.points });
                  return (
                    <Group listening={false}>
                      <Line points={ps.flatMap((p) => [p.x, p.y])} closed={tool === 'zone' && ps.length > 2} stroke={tokens.accent} strokeWidth={2} dash={[5, 4]} />
                      {ps.map((p, i) => (
                        <Circle key={i} x={p.x} y={p.y} radius={9} stroke={tokens.accent} strokeWidth={2} />
                      ))}
                    </Group>
                  );
                })()}
              {activeLayers
                .filter((l: any) => l.type === 'spotlight' && l.anchor)
                .map((l: any) => {
                  const p = pitchToStage(l.anchor.x, l.anchor.y);
                  const q = pitchToStage(l.anchor.x + (l.style?.radius_m ?? 4), l.anchor.y);
                  const q2 = pitchToStage(l.anchor.x, l.anchor.y - (l.style?.radius_m ?? 4));
                  const rx = Math.max(16, Math.hypot(q.x - p.x, q.y - p.y));
                  const ry = Math.max(8, Math.hypot(q2.x - p.x, q2.y - p.y));
                  return (
                    <Shape
                      key={l.id}
                      listening={false}
                      sceneFunc={(ctx, shape) => {
                        ctx.beginPath();
                        ctx.rect(0, 0, stageW, stageH);
                        ctx.ellipse(p.x, p.y, rx, ry, 0, 0, Math.PI * 2, true);
                        ctx.closePath();
                        ctx.fillStrokeShape(shape);
                      }}
                      fill={`rgba(0,0,0,${l.style?.opacity ?? 0.55})`}
                    />
                  );
                })}
              {activeLayers.map((l: any) => {
                const col = l.style?.color ?? tokens.home;
                if (l.type === 'spotlight' && l.anchor) {
                  const p = pitchToStage(l.anchor.x, l.anchor.y);
                  const q = pitchToStage(l.anchor.x + (l.style?.radius_m ?? 4), l.anchor.y);
                  const q2 = pitchToStage(l.anchor.x, l.anchor.y - (l.style?.radius_m ?? 4));
                  const rx = Math.max(16, Math.hypot(q.x - p.x, q.y - p.y));
                  const ry = Math.max(8, Math.hypot(q2.x - p.x, q2.y - p.y));
                  return <Circle key={l.id} x={p.x} y={p.y} radius={rx} scaleY={ry / rx} stroke="rgba(255,255,255,0.85)" strokeWidth={1.5} listening={false} />;
                }
                if (l.type === 'block_line' || l.type === 'polygon') {
                  const ps = followPoints(l);
                  if (ps.length < 2) return null;
                  const flat = ps.flatMap((p) => [p.x, p.y]);
                  return (
                    <Group key={l.id} listening={false}>
                      <Line
                        points={flat}
                        closed={l.type === 'polygon'}
                        stroke={col}
                        strokeWidth={l.style?.width ?? 2.5}
                        fill={l.type === 'polygon' ? hexA(col, l.style?.opacity ?? 0.22) : undefined}
                        lineJoin="round"
                        dash={l.style?.dashed ? [6, 4] : undefined}
                      />
                      {ps.map((p, i) => (
                        <Circle key={i} x={p.x} y={p.y} radius={3.5} fill={col} />
                      ))}
                    </Group>
                  );
                }
                if (l.type === 'ring' && l.anchor) {
                  const p = pitchToStage(l.anchor.x, l.anchor.y);
                  // a ring lies flat on the grass: squash it with the local perspective
                  const q = pitchToStage(l.anchor.x, l.anchor.y - (l.style?.radius_m ?? 2.2));
                  const r = pitchToStage(l.anchor.x + (l.style?.radius_m ?? 2.2), l.anchor.y);
                  const rx = Math.max(8, Math.hypot(r.x - p.x, r.y - p.y));
                  const ry = Math.max(4, Math.hypot(q.x - p.x, q.y - p.y));
                  return <Circle key={l.id} x={p.x} y={p.y} radius={rx} scaleY={ry / rx} stroke={col} strokeWidth={2.5} listening={false} />;
                }
                if (l.type === 'pitch_text' && l.anchor) {
                  const p = pitchToStage(l.anchor.x, l.anchor.y);
                  return <Text key={l.id} x={p.x + 6} y={p.y - 20} text={l.text ?? ''} fill={col} fontSize={15} fontStyle="600" fontFamily={tokens.font} listening={false} />;
                }
                if ((l.type === 'arrow' || l.type === 'distance_line') && l.points?.length >= 2) {
                  const p0 = pitchToStage(l.points[0].x, l.points[0].y);
                  const p1 = pitchToStage(l.points[1].x, l.points[1].y);
                  const all = (l.points as any[]).flatMap((q) => {
                    const pp = pitchToStage(q.x, q.y);
                    return [pp.x, pp.y];
                  });
                  return l.type === 'arrow' ? (
                    <Arrow key={l.id} points={all} stroke={col} fill={col} strokeWidth={3} lineCap="round" lineJoin="round" listening={false} />
                  ) : (
                    <Line key={l.id} points={[p0.x, p0.y, p1.x, p1.y]} stroke={col} strokeWidth={2} dash={[5, 4]} listening={false} />
                  );
                }
                return null;
              })}
            </Layer>
          </Stage>
        </div>
        {videoSrc && frame && showOverlay && (frame.scene_cut || frame.homography_quality <= 0.3) && (
          <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-black/60 px-2 py-1 text-[12px] text-ink-2">
            중계 화면이 아닌 장면이라 분석에서 뺐어요
          </div>
        )}
      </div>

      <footer className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex min-w-0 flex-wrap gap-1.5">
          {layers.length === 0 ? (
            <span className="text-[12px] text-muted">그린 것이 없어요</span>
          ) : (
            layers.map((l: any) => (
              <span key={l.id} className="inline-flex h-7 items-center gap-1 rounded-md border border-line pl-2.5 pr-1 text-[12px] text-ink-2">
                {layerName(l)} <span className="tabular-nums text-muted">{l.t_start.toFixed(1)}–{l.t_end.toFixed(1)}초</span>
                <button type="button" aria-label="지우기" onClick={() => removeTelestrationLayer(l.id)} className="icon-btn h-6 w-6">
                  ×
                </button>
              </span>
            ))
          )}
        </div>
        <div className="flex items-center gap-3">
          {exportMsg && <span className="text-[12px] text-ink-2">{exportMsg}</span>}
          {exportUrl && (
            <a href={exportUrl} download={exportName} className="btn-secondary btn-sm">
              <Download size={16} strokeWidth={1.5} />
              내려받기
            </a>
          )}
          <button type="button" onClick={handleExport} disabled={!projectState} className="btn-secondary btn-sm">
            그림 넣은 영상 만들기
          </button>
        </div>
      </footer>
    </section>
  );
};
