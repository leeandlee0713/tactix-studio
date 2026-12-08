import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Stage, Text } from 'react-konva';
import { api } from '../api/client';
import { exportTelestrationInBrowser } from '../engine/browserExport';
import { useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

export const VideoWorkspace: React.FC = () => {
  const {
    jobId,
    jobStatus,
    backendUrl,
    localVideoUrl,
    projectState,
    currentTime,
    duration,
    playing,
    playbackRate,
    freezeFrame,
    addTelestrationLayer,
    removeTelestrationLayer,
  } = useProjectStore();
  const videoRef = useRef<HTMLVideoElement>(null);
  const [tool, setTool] = useState<'ring' | 'pitch_text' | 'arrow'>('ring');
  const [textInput, setTextInput] = useState('하프스페이스 침투');
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [exportUrl, setExportUrl] = useState<string | null>(null);
  const [exportName, setExportName] = useState<string>('tactix_telestration.webm');

  const layers = projectState?.telestration_layers ?? [];
  const activeLayers = useMemo(
    () => layers.filter((l: any) => l.t_start <= currentTime && currentTime <= l.t_end),
    [layers, currentTime],
  );

  // Sync <video> time & playback rate with store clock
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    if (Math.abs(v.currentTime - currentTime) > 0.25) {
      v.currentTime = currentTime;
    }
    v.playbackRate = playbackRate;
    if (playing && !freezeFrame) {
      v.play().catch(() => {});
    } else {
      v.pause();
    }
  }, [currentTime, playing, playbackRate, freezeFrame]);

  const canvasW = 640;
  const canvasH = 360;
  const pitchToCanvas = (x: number, y: number) => ({
    cx: (x / 105) * canvasW,
    cy: (y / 68) * canvasH,
  });

  const handleStageClick = (e: any) => {
    const pos = e.target.getStage()?.getPointerPosition();
    if (!pos) return;
    const xM = Number(((pos.x / canvasW) * 105).toFixed(2));
    const yM = Number(((pos.y / canvasH) * 68).toFixed(2));
    const id = `layer-${Date.now()}`;
    if (tool === 'ring') {
      addTelestrationLayer({
        id,
        type: 'ring',
        t_start: Math.max(0, currentTime - 1),
        t_end: currentTime + 4,
        anchor: { x: xM, y: yM },
        style: { color: tokens.cyan, width: 3, radius_m: 2.2 },
      });
    } else if (tool === 'pitch_text') {
      addTelestrationLayer({
        id,
        type: 'pitch_text',
        t_start: Math.max(0, currentTime - 1),
        t_end: currentTime + 4,
        anchor: { x: xM, y: yM },
        text: textInput || '메모',
        style: { color: tokens.mint },
      });
    } else {
      addTelestrationLayer({
        id,
        type: 'arrow',
        t_start: Math.max(0, currentTime - 1),
        t_end: currentTime + 4,
        points: [
          { x: xM, y: yM },
          { x: Math.min(105, xM + 14), y: yM },
        ],
        style: { color: tokens.pink, width: 3 },
      });
    }
  };

  const handleExport = async () => {
    if (!projectState) return;
    setExportMsg('텔레스트레이션 영상 렌더링 중...');
    setExportUrl(null);
    try {
      if (backendUrl && jobId) {
        const res = await api.exportVideo(jobId, layers);
        setExportMsg(`완료 (${res.frames_written}프레임 · ${res.encoder})`);
        setExportUrl(`${backendUrl}${res.download_url}`);
        setExportName('tactix_telestration.mp4');
      } else {
        const res = await exportTelestrationInBrowser({
          layers,
          durationSec: Math.min(duration, 20),
          videoUrl: localVideoUrl,
          onProgress: (p) => setExportMsg(`브라우저 렌더링 중... ${Math.round(p * 100)}%`),
        });
        const blobUrl = URL.createObjectURL(res.blob);
        setExportMsg(`브라우저 내보내기 완료 (${res.encoder})`);
        setExportUrl(blobUrl);
        setExportName(res.filename);
      }
    } catch (err: any) {
      setExportMsg(`내보내기 실패: ${err.message}`);
    }
  };

  const videoReady = !jobStatus || ['done', 'needs_calibration'].includes(jobStatus.stage);
  const videoSrc =
    localVideoUrl ||
    (backendUrl && jobId && videoReady && projectState?.source?.type !== 'dataset'
      ? `${backendUrl}/api/jobs/${jobId}/video`
      : null);

  return (
    <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-[#f3f6fb]">
          영상 &amp; 텔레스트레이션 ({freezeFrame ? '프리즈 프레임' : playing ? '재생 중' : '일시정지'})
        </div>
        <div className="flex items-center gap-1.5">
          {(['ring', 'pitch_text', 'arrow'] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTool(t)}
              className={`px-2.5 py-1 rounded-lg text-xs border ${
                tool === t ? 'bg-[#22e1ff]/15 border-[#22e1ff] text-[#22e1ff]' : 'border-[#1b2740] text-[#8f9bb3]'
              }`}
            >
              {t === 'ring' ? '링' : t === 'pitch_text' ? '피치 텍스트' : '화살표'}
            </button>
          ))}
          <button
            type="button"
            onClick={handleExport}
            disabled={!projectState}
            className="px-3 py-1 rounded-lg text-xs font-semibold bg-[#62d6a8] text-[#062230] disabled:opacity-40"
          >
            영상 내보내기
          </button>
        </div>
      </div>

      {tool === 'pitch_text' && (
        <input
          value={textInput}
          onChange={(e) => setTextInput(e.target.value)}
          placeholder="텔레스트레이션 텍스트 입력 후 캔버스를 클릭하세요"
          className="px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] text-xs text-[#f3f6fb]"
        />
      )}

      <div className="relative w-full aspect-video max-w-[640px] mx-auto bg-[#070b16] rounded-xl overflow-hidden border border-[#1b2740]">
        {videoSrc ? (
          <video key={videoSrc} ref={videoRef} src={videoSrc} className="w-full h-full object-contain" muted playsInline />
        ) : (
          <div className="w-full h-full flex items-center justify-center text-xs text-[#8f9bb3]">
            클릭하여 텔레스트레이션 레이어를 배치하세요 (현재 시각 {currentTime.toFixed(1)}s)
          </div>
        )}
        <div className="absolute inset-0">
          <Stage width={canvasW} height={canvasH} onClick={handleStageClick}>
            <Layer>
              {activeLayers.map((l: any) => {
                const col = l.style?.color ?? tokens.cyan;
                if (l.type === 'ring' && l.anchor) {
                  const p = pitchToCanvas(l.anchor.x, l.anchor.y);
                  return <Circle key={l.id} x={p.cx} y={p.cy} radius={16} stroke={col} strokeWidth={3} />;
                }
                if (l.type === 'pitch_text' && l.anchor) {
                  const p = pitchToCanvas(l.anchor.x, l.anchor.y);
                  return <Text key={l.id} x={p.cx} y={p.cy} text={l.text ?? ''} fill={col} fontSize={14} fontStyle="bold" />;
                }
                if (l.type === 'arrow' && l.points?.length >= 2) {
                  const p0 = pitchToCanvas(l.points[0].x, l.points[0].y);
                  const p1 = pitchToCanvas(l.points[1].x, l.points[1].y);
                  return <Arrow key={l.id} points={[p0.cx, p0.cy, p1.cx, p1.cy]} stroke={col} fill={col} strokeWidth={3} />;
                }
                if (l.type === 'distance_line' && l.points?.length >= 2) {
                  const p0 = pitchToCanvas(l.points[0].x, l.points[0].y);
                  const p1 = pitchToCanvas(l.points[1].x, l.points[1].y);
                  return (
                    <Group key={l.id}>
                      <Line points={[p0.cx, p0.cy, p1.cx, p1.cy]} stroke={col} strokeWidth={2} dash={[5, 4]} />
                    </Group>
                  );
                }
                return null;
              })}
            </Layer>
          </Stage>
        </div>
      </div>

      {exportMsg && (
        <div className="text-xs text-[#62d6a8] flex items-center justify-between">
          <span>{exportMsg}</span>
          {exportUrl && (
            <a href={exportUrl} className="underline text-[#22e1ff]" download={exportName}>
              다운로드 ({exportName})
            </a>
          )}
        </div>
      )}

      {layers.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {layers.map((l: any) => (
            <span
              key={l.id}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#0e1626] border border-[#1b2740] text-[11px] text-[#c5cee0]"
            >
              {l.type} ({l.t_start.toFixed(1)}–{l.t_end.toFixed(1)}s)
              <button type="button" onClick={() => removeTelestrationLayer(l.id)} className="text-[#ff5d8f]">
                ✕
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
