/**
 * 100% client-side analysis of a local MP4/MOV/WebM file.
 * Decodes frames with <video> + an offscreen <canvas> and hands them to `visionCore`, which models
 * the TV camera (pan, tilt, zoom) so players stay put on the board when only the camera moves.
 */
import type { TrackRow } from '../store/projectStore';
import { computeTacticalMetrics } from './analytics';
import type { FrameMetaRow } from './homography';
import { analyseFrame, buildClip, type FrameObservation } from './visionCore';

export interface BrowserVisionProgress {
  stage: string;
  progress: number;
  message: string;
}

export interface BrowserVisionSummary {
  /** Share of sampled frames that were usable wide shots (not close-ups or replays). */
  usableRatio: number;
  /** Share of usable frames where the far touchline was found, i.e. the camera fit is solid. */
  touchlineRatio: number;
  rig: { camX: number; dist: number; height: number };
}

export async function analyzeVideoInBrowser(
  file: File,
  onProgress?: (p: BrowserVisionProgress) => void,
  sampleFps = 5,
): Promise<{
  videoUrl: string;
  projectState: any;
  metrics: any;
  tracks: TrackRow[];
  frames: FrameMetaRow[];
  summary: BrowserVisionSummary;
}> {
  const videoUrl = URL.createObjectURL(file);
  const video = document.createElement('video');
  video.src = videoUrl;
  video.muted = true;
  video.playsInline = true;

  await new Promise<void>((resolve, reject) => {
    video.onloadedmetadata = () => resolve();
    video.onerror = () => reject(new Error('브라우저에서 이 영상 코덱을 열 수 없습니다 (MP4/H.264 또는 WebM 권장).'));
  });

  const duration = Math.max(1, video.duration || 10);
  const vw = video.videoWidth || 1280;
  const vh = video.videoHeight || 720;

  const aw = Math.min(640, vw);
  const ah = Math.max(90, Math.round((vh / vw) * aw));
  const canvas = document.createElement('canvas');
  canvas.width = aw;
  canvas.height = ah;
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!;

  const step = 1 / Math.max(1, sampleFps);
  const maxDuration = Math.min(duration, 300); // up to 5 minutes per run in the browser
  const sampleTimes: number[] = [];
  for (let t = 0; t < maxDuration; t += step) {
    sampleTimes.push(Number(t.toFixed(3)));
  }

  const observations: FrameObservation[] = [];
  let prevGray: Float32Array | null = null;
  for (let idx = 0; idx < sampleTimes.length; idx++) {
    const t = sampleTimes[idx];
    video.currentTime = t;
    await new Promise<void>((resolve) => {
      video.onseeked = () => resolve();
    });
    ctx.drawImage(video, 0, 0, aw, ah);
    const imgData = ctx.getImageData(0, 0, aw, ah).data;
    const { obs, gray } = analyseFrame(imgData, aw, ah, vw / aw, t, prevGray);
    prevGray = gray;
    observations.push(obs);
    if (onProgress && (idx % 3 === 0 || idx === sampleTimes.length - 1)) {
      onProgress({
        stage: 'detection',
        progress: 0.05 + 0.8 * ((idx + 1) / sampleTimes.length),
        message: `장면 읽는 중 ${idx + 1}/${sampleTimes.length}`,
      });
    }
    // let the page breathe so the progress bar repaints
    if (idx % 8 === 0) await new Promise((r) => setTimeout(r, 0));
  }

  const res = finishBrowserAnalysis(observations, vw, vh, {
    filename: file.name,
    durationSec: duration,
    analysedSec: maxDuration,
    sampleFps,
    youtube: null,
    onProgress,
  });
  return { videoUrl, ...res };
}

export interface FinishMeta {
  filename: string;
  durationSec: number;
  analysedSec: number;
  sampleFps: number;
  youtube: { url: string; start_sec: number; end_sec: number } | null;
  onProgress?: (p: BrowserVisionProgress) => void;
}

/** Camera model, tracks, project state and metrics from per-frame observations (file or live capture). */
export function finishBrowserAnalysis(
  observations: FrameObservation[],
  vw: number,
  vh: number,
  meta: FinishMeta,
): { projectState: any; metrics: any; tracks: TrackRow[]; frames: FrameMetaRow[]; summary: BrowserVisionSummary } {
  const { onProgress, sampleFps } = meta;
  const duration = meta.durationSec;
  const maxDuration = meta.analysedSec;
  const file = { name: meta.filename };
  onProgress?.({ stage: 'camera', progress: 0.87, message: '카메라 움직임 맞추는 중' });
  const clip = buildClip(observations, vw, vh);
  const tracks: TrackRow[] = clip.tracks;
  const frames: FrameMetaRow[] = clip.frames;

  onProgress?.({ stage: 'analytics', progress: 0.93, message: '전술 지표 계산 중' });

  const projectState = {
    schema_version: '2.1.0',
    project_id: `local-${Date.now()}`,
    source: {
      type: meta.youtube ? 'youtube' : 'local',
      youtube: meta.youtube,
      local: meta.youtube ? null : { filename: file.name, path_hint: file.name },
      dataset: null,
      fingerprint: {
        duration_sec: Number(duration.toFixed(3)),
        fps: sampleFps,
        width: vw,
        height: vh,
        sha256: null,
      },
    },
    pitch: { length_m: 105.0, width_m: 68.0 },
    periods: [{ period: 1, start_sec: 0.0, end_sec: Number(maxDuration.toFixed(3)), home_attack_direction: 'ltr' }],
    calibration: { keyframes: [] },
    teams: { home: { name: '우리팀', color: '#22e1ff' }, away: { name: '상대팀', color: '#ff5d8f' } },
    roster: [],
    id_merges: [],
    telestration_layers: [],
    ui: { board_overlays: ['line_gaps'], playback_rate: 1.0, label_mode: 'number' },
    artifacts: { tracks_dir: 'tracks/', metrics: 'tactical_metrics.json', job_id: null },
    // shirt colours found by the browser engine; the user still picks which one is 'our team'
    team_setup: {
      palette: { team_a: clip.teamColors.home, team_b: clip.teamColors.away },
      colors: { home: { hex: clip.teamColors.home.hex }, away: { hex: clip.teamColors.away.hex } },
      home_key: 'team_a',
      confirmed: false,
    },
  };

  const { metrics, enrichedTracks } = computeTacticalMetrics(tracks, frames, projectState);
  onProgress?.({ stage: 'done', progress: 1.0, message: '분석 완료' });

  return {
    projectState,
    metrics,
    tracks: enrichedTracks,
    frames,
    summary: { usableRatio: clip.usableRatio, touchlineRatio: clip.touchlineRatio, rig: clip.rig },
  };
}
