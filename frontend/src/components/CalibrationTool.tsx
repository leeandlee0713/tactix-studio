import React, { useEffect, useState } from 'react';
import { api } from '../api/client';
import { useProjectStore } from '../store/projectStore';

const PRESET_PITCH_CORNERS = [
  [0, 0],
  [105, 0],
  [105, 68],
  [0, 68],
];

export const CalibrationTool: React.FC = () => {
  const {
    jobId,
    jobStatus,
    backendUrl,
    currentTime,
    projectState,
    reprojectLocal,
    setMetrics,
    setProjectState,
    setJobLoaded,
    setJobStatus,
  } = useProjectStore();

  const defaultImgPtsForVideo = (state: any): number[][] => {
    const w = Number(state?.source?.fingerprint?.width) || 1280;
    const h = Number(state?.source?.fingerprint?.height) || 720;
    return [
      [Math.round(w * 0.08), Math.round(h * 0.34)],
      [Math.round(w * 0.92), Math.round(h * 0.34)],
      [Math.round(w * 0.98), Math.round(h * 0.92)],
      [Math.round(w * 0.02), Math.round(h * 0.92)],
    ];
  };

  const [imgPts, setImgPts] = useState<number[][]>(() => defaultImgPtsForVideo(projectState));
  const [pitchPts, setPitchPts] = useState<number[][]>(PRESET_PITCH_CORNERS);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    setStatus(null);
    const kfs = projectState?.calibration?.keyframes;
    if (Array.isArray(kfs) && kfs.length > 0 && Array.isArray(kfs[0]?.image_pts) && kfs[0].image_pts.length >= 4) {
      setImgPts(kfs[0].image_pts.slice(0, 4).map((p: number[]) => [Math.round(p[0]), Math.round(p[1])]));
      if (Array.isArray(kfs[0]?.pitch_pts) && kfs[0].pitch_pts.length >= 4) {
        setPitchPts(kfs[0].pitch_pts.slice(0, 4).map((p: number[]) => [Number(p[0]), Number(p[1])]));
      }
    } else {
      setImgPts(defaultImgPtsForVideo(projectState));
      setPitchPts(PRESET_PITCH_CORNERS);
    }
  }, [projectState?.project_id, jobId]);

  const keyframes = projectState?.calibration?.keyframes ?? [];

  const updatePt = (
    setter: React.Dispatch<React.SetStateAction<number[][]>>,
    idx: number,
    axis: 0 | 1,
    val: string,
  ) => {
    const num = Number(val);
    if (Number.isNaN(num)) return;
    setter((prev) => prev.map((pt, i) => (i === idx ? (axis === 0 ? [num, pt[1]] : [pt[0], num]) : pt)));
  };

  const handleApply = async () => {
    const kf = { t: Number(currentTime.toFixed(2)), image_pts: imgPts, pitch_pts: pitchPts };
    if (backendUrl && jobId) {
      setStatus('서버 재투영 및 지표 재계산 중...');
      try {
        const res = await api.calibrate(jobId, kf);
        const [result, tracksRes] = await Promise.all([api.getResult(jobId), api.getTracks(jobId)]);
        const nextMetrics = res.metrics ?? result.metrics;
        const nextState = result.project_state ?? (projectState
          ? {
              ...projectState,
              calibration: {
                ...(projectState.calibration ?? {}),
                keyframes: res.keyframes ?? [...(projectState.calibration?.keyframes ?? []), kf],
              },
            }
          : null);
        if (nextState) {
          setJobLoaded(jobId, nextMetrics, nextState, tracksRes.tracks);
        } else {
          if (nextMetrics) setMetrics(nextMetrics);
          if (res.keyframes && projectState) {
            setProjectState({
              ...projectState,
              calibration: { ...(projectState.calibration ?? {}), keyframes: res.keyframes },
            });
          }
        }
        if (jobStatus?.stage === 'needs_calibration') {
          setJobStatus({ ...jobStatus, stage: 'done', progress: 1.0, message: '호모그래피 보정 및 지표 재계산 완료' });
        }
        setStatus(`t=${kf.t}s 서버 보정 적용 완료`);
      } catch (err: any) {
        setStatus(`보정 오류: ${err.message}`);
      }
      return;
    }
    if (!projectState) {
      setStatus('먼저 데모나 영상을 불러오세요.');
      return;
    }
    reprojectLocal(kf);
    setStatus(`t=${kf.t}s 브라우저 재투영 및 지표 재계산 완료`);
  };

  return (
    <div id="calibration-panel" className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 text-xs flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-bold text-[#f3f6fb]">호모그래피 보정 (4점 키프레임)</h3>
        <span className="text-[#8f9bb3]">현재 시각 t = {currentTime.toFixed(1)}s</span>
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div>
          <div className="text-[#8f9bb3] mb-1">영상 픽셀 좌표 (px)</div>
          {imgPts.map((pt, i) => (
            <div key={i} className="flex items-center gap-1.5 mb-1">
              <span className="text-[#62d6a8] w-4">P{i + 1}</span>
              <input
                type="number"
                value={pt[0]}
                onChange={(e) => updatePt(setImgPts, i, 0, e.target.value)}
                className="w-20 px-2 py-1 rounded bg-[#0e1626] border border-[#1b2740]"
              />
              <input
                type="number"
                value={pt[1]}
                onChange={(e) => updatePt(setImgPts, i, 1, e.target.value)}
                className="w-20 px-2 py-1 rounded bg-[#0e1626] border border-[#1b2740]"
              />
            </div>
          ))}
        </div>
        <div>
          <div className="text-[#8f9bb3] mb-1">피치 좌표 (105×68m)</div>
          {pitchPts.map((pt, i) => (
            <div key={i} className="flex items-center gap-1.5 mb-1">
              <span className="text-[#22e1ff] w-4">M{i + 1}</span>
              <input
                type="number"
                value={pt[0]}
                onChange={(e) => updatePt(setPitchPts, i, 0, e.target.value)}
                className="w-20 px-2 py-1 rounded bg-[#0e1626] border border-[#1b2740]"
              />
              <input
                type="number"
                value={pt[1]}
                onChange={(e) => updatePt(setPitchPts, i, 1, e.target.value)}
                className="w-20 px-2 py-1 rounded bg-[#0e1626] border border-[#1b2740]"
              />
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-center justify-between">
        <span className="text-[#8f9bb3]">등록된 키프레임: {keyframes.length}개</span>
        <button
          type="button"
          onClick={handleApply}
          className="px-3 py-1.5 rounded-lg bg-[#22e1ff] text-[#062230] font-semibold"
        >
          현재 시각에 보정 적용
        </button>
      </div>
      {status && <div className="text-[#62d6a8]">{status}</div>}
    </div>
  );
};
