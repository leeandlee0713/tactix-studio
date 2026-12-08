import { Crosshair, Trash2 } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { api } from '../api/client';
import { LANDMARKS } from '../data/landmarks';
import { useProjectStore } from '../store/projectStore';

/**
 * 4-point calibration: pick a pitch spot you can see (say, a penalty box corner), click it on the
 * video, repeat for 4 spots, apply. The fix is carried through the camera movement of the whole clip.
 */
export const CalibrationTool: React.FC = () => {
  const {
    jobId,
    backendUrl,
    currentTime,
    projectState,
    calibPoints,
    calibPicking,
    localVideoUrl,
    setCalibPicking,
    removeCalibPoint,
    clearCalibPoints,
    reprojectLocal,
    setMetrics,
    setProjectState,
    setJobLoaded,
    setPlaying,
    jobStatus,
    setJobStatus,
  } = useProjectStore();
  const [landmarkId, setLandmarkId] = useState(LANDMARKS[0].id);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    setStatus(null);
  }, [projectState?.project_id, jobId]);

  const keyframes = projectState?.calibration?.keyframes ?? [];
  const hasVideo = !!localVideoUrl || (!!backendUrl && !!jobId);
  const used = new Set(calibPoints.map((p) => p.id));

  const startPick = () => {
    const lm = LANDMARKS.find((l) => l.id === landmarkId);
    if (!lm) return;
    setPlaying(false);
    setCalibPicking(lm);
    // move the selector to the next unused spot for the next round
    const next = LANDMARKS.find((l) => l.id !== lm.id && !used.has(l.id));
    if (next) setLandmarkId(next.id);
  };

  const handleApply = async () => {
    if (calibPoints.length < 4) return;
    const kf = {
      t: Number(currentTime.toFixed(2)),
      image_pts: calibPoints.map((p) => p.img),
      pitch_pts: calibPoints.map((p) => p.pitch),
    };
    if (backendUrl && jobId) {
      setStatus('서버에서 다시 계산하는 중');
      try {
        const res = await api.calibrate(jobId, kf);
        const [result, tracksRes] = await Promise.all([api.getResult(jobId), api.getTracks(jobId)]);
        const nextMetrics = res.metrics ?? result.metrics;
        const nextState =
          result.project_state ??
          (projectState
            ? {
                ...projectState,
                calibration: {
                  ...(projectState.calibration ?? {}),
                  keyframes: res.keyframes ?? [...(projectState.calibration?.keyframes ?? []), kf],
                },
              }
            : null);
        if (nextState) setJobLoaded(jobId, nextMetrics, nextState, tracksRes.tracks);
        else {
          if (nextMetrics) setMetrics(nextMetrics);
          if (res.keyframes && projectState) {
            setProjectState({ ...projectState, calibration: { ...(projectState.calibration ?? {}), keyframes: res.keyframes } });
          }
        }
        if (jobStatus?.stage === 'needs_calibration') {
          setJobStatus({ ...jobStatus, stage: 'done', progress: 1, message: '위치를 맞추고 지표를 다시 계산했어요' });
        }
        setStatus(`${kf.t}초 장면 기준으로 맞췄어요`);
        clearCalibPoints();
      } catch (err: any) {
        setStatus(`맞추지 못했어요: ${err.message}`);
      }
      return;
    }
    if (!projectState) {
      setStatus('먼저 영상을 올리거나 예시 경기를 불러오세요');
      return;
    }
    reprojectLocal(kf);
    setStatus(`${kf.t}초 장면 기준으로 전체 영상을 다시 계산했어요`);
    clearCalibPoints();
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="text-[13px] leading-relaxed text-ink-2">
        자동 인식이 어긋나 보이면, 영상을 멈추고 화면에 보이는 경기장 지점 4곳을 찍어 주세요. 한 장면만 맞춰도 카메라가 움직인 나머지 구간에 함께 적용돼요.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <select value={landmarkId} onChange={(e) => setLandmarkId(e.target.value)} className="field min-w-0 flex-1" aria-label="경기장 지점">
          {LANDMARKS.map((l) => (
            <option key={l.id} value={l.id}>
              {used.has(l.id) ? '✓ ' : ''}
              {l.name}
            </option>
          ))}
        </select>
        <button type="button" onClick={startPick} disabled={!hasVideo} className="btn-secondary">
          <Crosshair size={16} strokeWidth={1.5} />
          {calibPicking ? '영상에서 클릭' : '영상에서 찍기'}
        </button>
      </div>
      {!hasVideo && <p className="text-[12px] text-muted">영상을 올리면 사용할 수 있어요</p>}

      <ol className="flex flex-col divide-y divide-line rounded-lg border border-line">
        {calibPoints.length === 0 && <li className="px-3 py-3 text-[13px] text-muted">찍은 지점이 없어요 (4곳 필요)</li>}
        {calibPoints.map((p, i) => (
          <li key={p.id} className="flex h-10 items-center gap-3 px-3 text-[13px]">
            <span className="w-4 tabular-nums text-muted">{i + 1}</span>
            <span className="min-w-0 flex-1 truncate text-ink">{p.name}</span>
            <span className="font-mono text-[12px] tabular-nums text-muted">
              {p.img[0]}, {p.img[1]}
            </span>
            <button type="button" aria-label="지우기" onClick={() => removeCalibPoint(p.id)} className="icon-btn h-7 w-7">
              <Trash2 size={16} strokeWidth={1.5} />
            </button>
          </li>
        ))}
      </ol>

      <div className="flex items-center justify-between gap-3">
        <span className="text-[12px] text-muted tabular-nums">
          {keyframes.length > 0 ? `적용된 기준 장면 ${keyframes.length}개` : '아직 자동 인식만 사용 중'}
        </span>
        <div className="flex gap-2">
          {calibPoints.length > 0 && (
            <button type="button" onClick={clearCalibPoints} className="btn-ghost">
              다시 찍기
            </button>
          )}
          <button type="button" onClick={handleApply} disabled={calibPoints.length < 4} className="btn-primary">
            {calibPoints.length < 4 ? `${4 - calibPoints.length}곳 더 필요` : '이 장면 기준으로 맞추기'}
          </button>
        </div>
      </div>
      {status && <p className="text-[13px] text-accent">{status}</p>}
    </div>
  );
};
