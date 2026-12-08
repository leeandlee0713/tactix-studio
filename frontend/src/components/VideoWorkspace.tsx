import { Circle as CircleIcon, Download, MoveUpRight, Type } from 'lucide-react';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Stage, Text } from 'react-konva';
import { api } from '../api/client';
import { pitchPolylines } from '../data/landmarks';
import { exportTelestrationInBrowser } from '../engine/browserExport';
import { frameMetaAt, invert3x3, projectPoint } from '../engine/homography';
import { useElementWidth } from '../hooks/useElementWidth';
import { useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

type Tool = 'ring' | 'pitch_text' | 'arrow';

const TOOLS: Array<{ id: Tool; label: string; icon: React.ReactNode }> = [
  { id: 'ring', label: '원', icon: <CircleIcon size={16} strokeWidth={1.5} /> },
  { id: 'arrow', label: '화살표', icon: <MoveUpRight size={16} strokeWidth={1.5} /> },
  { id: 'pitch_text', label: '글자', icon: <Type size={16} strokeWidth={1.5} /> },
];

const POLYLINES = pitchPolylines(1.5);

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
    if (Math.abs(v.currentTime - currentTime) > 0.25) v.currentTime = currentTime;
    v.playbackRate = playbackRate;
    if (playing && !freezeFrame) v.play().catch(() => {});
    else v.pause();
  }, [currentTime, playing, playbackRate, freezeFrame]);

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

  const feet = useMemo(() => {
    if (!showOverlay || !videoSrc || !tracks.length) return [];
    let bestT = Infinity;
    for (const r of tracks) if (Math.abs(r.t - currentTime) < Math.abs(bestT - currentTime)) bestT = r.t;
    if (Math.abs(bestT - currentTime) > 0.3) return [];
    return tracks.filter((r) => r.t === bestT && r.cls !== 'ball');
  }, [tracks, currentTime, showOverlay, videoSrc]);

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
    } else if (tool === 'pitch_text') {
      addTelestrationLayer({ id, type: 'pitch_text', t_start, t_end, anchor: { x: xM, y: yM }, text: textInput || '메모', style: { color: '#ffffff' } });
    } else {
      addTelestrationLayer({
        id,
        type: 'arrow',
        t_start,
        t_end,
        points: [
          { x: xM, y: yM },
          { x: Math.min(105, xM + 12), y: yM },
        ],
        style: { color: tokens.away, width: 3 },
      });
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

  const layerName = (type: string) => (type === 'ring' ? '원' : type === 'pitch_text' ? '글자' : type === 'arrow' ? '화살표' : '선');

  return (
    <section className="panel flex flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
        <div className="flex items-baseline gap-3">
          <h2 className="panel-title">영상</h2>
          <span className="text-[13px] text-ink-2">
            {calibPicking ? `영상에서 ‘${calibPicking.name}’을 클릭하세요` : '영상을 클릭하면 그림이 경기장 위에 붙어요'}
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
              <button key={t.id} type="button" aria-pressed={tool === t.id} onClick={() => setTool(t.id)} className="seg-btn" title={t.label}>
                {t.icon}
                <span>{t.label}</span>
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
              {activeLayers.map((l: any) => {
                const col = l.style?.color ?? tokens.home;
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
                  return l.type === 'arrow' ? (
                    <Arrow key={l.id} points={[p0.x, p0.y, p1.x, p1.y]} stroke={col} fill={col} strokeWidth={3} listening={false} />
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
                {layerName(l.type)} <span className="tabular-nums text-muted">{l.t_start.toFixed(1)}–{l.t_end.toFixed(1)}초</span>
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
