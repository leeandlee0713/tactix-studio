import { create } from 'zustand';
import { getSavedBackendUrl, saveBackendUrl } from '../api/client';
import { computeTacticalMetrics } from '../engine/analytics';
import { type FrameMetaRow, type KeyframeCalib, reprojectTracksWithKeyframes } from '../engine/homography';
import { type FormationName, generateSyntheticMatch } from '../engine/synthetic';

export type LabelMode = 'number' | 'position' | 'name';

export type BoardOverlay =
  | 'avg_formation_in'
  | 'avg_formation_out'
  | 'position_labels'
  | 'line_gaps'
  | 'ball_heatmap_in'
  | 'ball_heatmap_out'
  | 'trails'
  | 'visibility';

export interface TrackRow {
  t: number;
  period: number;
  track_id: number;
  role_slot: number;
  jersey_num: number;
  cls: 'player' | 'goalkeeper' | 'referee' | 'ball';
  team: 'home' | 'away' | 'none';
  x: number;
  y: number;
  px_x: number;
  px_y: number;
  conf: number;
  interpolated: boolean;
  airborne_suspected: boolean;
}

const LOCAL_STATE_KEY = 'tactix_last_project_state';

function persistLocalState(state: any) {
  try {
    if (state) localStorage.setItem(LOCAL_STATE_KEY, JSON.stringify(state));
  } catch {
    // ignore storage quota errors
  }
}

interface ProjectStore {
  jobId: string | null;
  jobStatus: any | null;
  projectState: any | null;
  metrics: any | null;
  tracks: TrackRow[];
  framesMeta: FrameMetaRow[];
  localVideoUrl: string | null;
  backendUrl: string;
  currentTime: number;
  duration: number;
  playing: boolean;
  playbackRate: number;
  loopRange: [number, number] | null;
  freezeFrame: boolean;
  labelMode: LabelMode;
  overlays: Record<BoardOverlay, boolean>;
  selectedTeam: 'home' | 'away';
  boardOrientation: 'landscape' | 'portrait';
  /** How trustworthy the last browser video analysis is (null for demos and server jobs). */
  analysisSummary: { usableRatio: number; touchlineRatio: number; rig: { camX: number; dist: number; height: number } } | null;

  /** Points placed on the video for calibration: picture pixel + known pitch spot. */
  calibPoints: Array<{ id: string; name: string; img: [number, number]; pitch: [number, number] }>;
  calibPicking: { id: string; name: string; x: number; y: number } | null;
  setCalibPicking: (landmark: { id: string; name: string; x: number; y: number } | null) => void;
  addCalibPoint: (p: { id: string; name: string; img: [number, number]; pitch: [number, number] }) => void;
  removeCalibPoint: (id: string) => void;
  clearCalibPoints: () => void;
  setBoardOrientation: (o: 'landscape' | 'portrait') => void;
  setAnalysisSummary: (s: ProjectStore['analysisSummary']) => void;
  setBackendUrl: (url: string) => void;
  setLocalVideoUrl: (url: string | null) => void;
  setJobLoaded: (jobId: string | null, metrics: any, projectState: any, tracks: TrackRow[], framesMeta?: FrameMetaRow[]) => void;
  loadDemoLocal: (formation?: FormationName, durationSec?: number) => { metrics: any; projectState: any };
  recalculateLocal: (patch?: Record<string, any>) => any;
  reprojectLocal: (kf: KeyframeCalib) => any;
  setJobStatus: (status: any) => void;
  setMetrics: (metrics: any) => void;
  setProjectState: (state: any) => void;
  setCurrentTime: (t: number) => void;
  setPlaying: (playing: boolean) => void;
  setPlaybackRate: (rate: number) => void;
  setLoopRange: (range: [number, number] | null) => void;
  setFreezeFrame: (freeze: boolean) => void;
  setLabelMode: (mode: LabelMode) => void;
  toggleOverlay: (key: BoardOverlay) => void;
  setSelectedTeam: (team: 'home' | 'away') => void;
  addTelestrationLayer: (layer: any) => void;
  removeTelestrationLayer: (id: string) => void;
  addCalibrationKeyframe: (kf: KeyframeCalib) => void;
  serializeProjectState: () => string;
  restoreProjectState: (jsonStr: string) => any;
}

export const useProjectStore = create<ProjectStore>((set, get) => ({
  jobId: null,
  jobStatus: null,
  projectState: null,
  metrics: null,
  tracks: [],
  framesMeta: [],
  localVideoUrl: null,
  backendUrl: getSavedBackendUrl(),
  currentTime: 0,
  duration: 30,
  playing: false,
  playbackRate: 1.0,
  loopRange: null,
  freezeFrame: false,
  labelMode: 'number',
  overlays: {
    avg_formation_in: false,
    avg_formation_out: false,
    position_labels: true,
    line_gaps: true,
    ball_heatmap_in: false,
    ball_heatmap_out: false,
    trails: true,
    visibility: true,
  },
  selectedTeam: 'home',
  boardOrientation: (() => {
    try {
      return (localStorage.getItem('tactix_board_orientation') as 'landscape' | 'portrait') || 'landscape';
    } catch {
      return 'landscape';
    }
  })(),
  analysisSummary: null,
  calibPoints: [],
  calibPicking: null,
  setCalibPicking: (calibPicking) => set({ calibPicking }),
  addCalibPoint: (p) => set((s) => ({ calibPoints: [...s.calibPoints.filter((q) => q.id !== p.id), p], calibPicking: null })),
  removeCalibPoint: (id) => set((s) => ({ calibPoints: s.calibPoints.filter((q) => q.id !== id) })),
  clearCalibPoints: () => set({ calibPoints: [], calibPicking: null }),

  setBoardOrientation: (boardOrientation) => {
    try {
      localStorage.setItem('tactix_board_orientation', boardOrientation);
    } catch {
      // ignore
    }
    set({ boardOrientation });
  },
  setAnalysisSummary: (analysisSummary) => set({ analysisSummary }),

  setBackendUrl: (url) => {
    saveBackendUrl(url);
    set({ backendUrl: url.trim().replace(/\/+$/, '') });
  },

  setLocalVideoUrl: (localVideoUrl) => {
    const prev = get().localVideoUrl;
    if (prev && prev !== localVideoUrl && prev.startsWith('blob:')) {
      try {
        URL.revokeObjectURL(prev);
      } catch {
        // ignore
      }
    }
    set({ localVideoUrl });
  },

  setJobLoaded: (jobId, metrics, projectState, tracks, framesMeta) => {
    const dur = metrics?.segment?.end_sec ?? projectState?.source?.fingerprint?.duration_sec ?? 30;
    persistLocalState(projectState);
    set({
      jobId,
      metrics,
      projectState,
      tracks,
      framesMeta: framesMeta ?? get().framesMeta,
      currentTime: metrics?.segment?.start_sec ?? 0,
      duration: Math.max(1, dur),
      playing: false,
    });
  },

  loadDemoLocal: (formation = '4-4-2', durationSec = 30) => {
    const match = generateSyntheticMatch({
      formation,
      durationSec,
      fps: 10,
      occlusionRatio: 0.12,
      noiseM: 0.7,
      seed: 42,
    });
    const projectState: any = {
      schema_version: '2.0.0',
      project_id: `demo-${formation}-${Date.now()}`,
      source: {
        type: 'dataset',
        youtube: null,
        local: null,
        dataset: `demo-${formation}`,
        fingerprint: { duration_sec: durationSec, fps: 10, width: 1920, height: 1080, sha256: null },
      },
      pitch: { length_m: 105.0, width_m: 68.0 },
      periods: match.groundTruth.periods,
      calibration: { keyframes: [] },
      teams: { home: { name: 'Home', color: '#22e1ff' }, away: { name: 'Away', color: '#ff5d8f' } },
      roster: [],
      id_merges: [],
      telestration_layers: [],
      ui: { board_overlays: ['avg_formation', 'line_gaps'], playback_rate: 1.0, label_mode: 'number' },
      artifacts: { tracks_dir: 'tracks/', metrics: 'tactical_metrics.json', job_id: null },
    };
    const { metrics, enrichedTracks } = computeTacticalMetrics(match.tracks, match.frames, projectState);
    for (const tm of ['home', 'away'] as const) {
      for (const p of metrics.teams[tm].player_avg_positions) {
        projectState.roster.push({
          player_key: p.player_key,
          track_ids: p.track_ids,
          team: tm,
          number: p.jersey_num,
          number_source: p.jersey_num !== null ? 'dataset' : 'default',
          name: p.name ?? '',
          position_override: null,
        });
      }
    }
    get().setLocalVideoUrl(null);
    persistLocalState(projectState);
    set({
      jobId: null,
      jobStatus: { stage: 'done', progress: 1.0, message: `예시 경기 (${formation})` },
      analysisSummary: null,
      projectState,
      metrics,
      tracks: enrichedTracks,
      framesMeta: match.frames,
      currentTime: 0,
      duration: durationSec,
      playing: false,
    });
    return { metrics, projectState };
  },

  recalculateLocal: (patch) => {
    const { tracks, framesMeta, projectState } = get();
    if (!projectState) return null;
    const nextState = { ...projectState, ...(patch ?? {}) };
    const { metrics, enrichedTracks } = computeTacticalMetrics(tracks, framesMeta, nextState);
    persistLocalState(nextState);
    set({ projectState: nextState, metrics, tracks: enrichedTracks });
    return metrics;
  },

  reprojectLocal: (kf) => {
    const { tracks, framesMeta, projectState } = get();
    if (!projectState) return null;
    const prevKfs = (projectState.calibration?.keyframes ?? []).filter((k: any) => Math.abs(k.t - kf.t) > 1e-3);
    const nextKfs = [...prevKfs, kf].sort((a, b) => a.t - b.t);
    const { tracks: reprojTracks, frames: reprojFrames } = reprojectTracksWithKeyframes(tracks, framesMeta, nextKfs);
    const nextState = { ...projectState, calibration: { keyframes: nextKfs } };
    const { metrics, enrichedTracks } = computeTacticalMetrics(reprojTracks, reprojFrames, nextState);
    persistLocalState(nextState);
    set({ projectState: nextState, tracks: enrichedTracks, framesMeta: reprojFrames, metrics });
    return metrics;
  },

  setJobStatus: (jobStatus) => set({ jobStatus }),
  setMetrics: (metrics) => set({ metrics }),
  setProjectState: (projectState) => {
    persistLocalState(projectState);
    set({ projectState });
  },
  setCurrentTime: (t) => {
    const { duration, loopRange } = get();
    let clamped = Math.max(0, Math.min(duration, t));
    if (loopRange && clamped > loopRange[1]) {
      clamped = loopRange[0];
    }
    set({ currentTime: clamped });
  },
  setPlaying: (playing) => set({ playing }),
  setPlaybackRate: (playbackRate) =>
    set((s) => {
      const nextState = s.projectState
        ? { ...s.projectState, ui: { ...s.projectState.ui, playback_rate: playbackRate } }
        : s.projectState;
      persistLocalState(nextState);
      return { playbackRate, projectState: nextState };
    }),
  setLoopRange: (loopRange) => set({ loopRange }),
  setFreezeFrame: (freezeFrame) => set({ freezeFrame }),
  setLabelMode: (labelMode) =>
    set((s) => {
      const nextState = s.projectState
        ? { ...s.projectState, ui: { ...s.projectState.ui, label_mode: labelMode } }
        : s.projectState;
      persistLocalState(nextState);
      return { labelMode, projectState: nextState };
    }),
  toggleOverlay: (key) =>
    set((s) => ({
      overlays: { ...s.overlays, [key]: !s.overlays[key] },
    })),
  setSelectedTeam: (selectedTeam) => set({ selectedTeam }),

  addTelestrationLayer: (layer) =>
    set((s) => {
      if (!s.projectState) return s;
      const nextState = {
        ...s.projectState,
        telestration_layers: [...(s.projectState.telestration_layers ?? []), layer],
      };
      persistLocalState(nextState);
      return { projectState: nextState };
    }),

  removeTelestrationLayer: (id) =>
    set((s) => {
      if (!s.projectState) return s;
      const nextState = {
        ...s.projectState,
        telestration_layers: (s.projectState.telestration_layers ?? []).filter((l: any) => l.id !== id),
      };
      persistLocalState(nextState);
      return { projectState: nextState };
    }),

  addCalibrationKeyframe: (kf) =>
    set((s) => {
      if (!s.projectState) return s;
      const prev = (s.projectState.calibration?.keyframes ?? []).filter((k: any) => Math.abs(k.t - kf.t) > 1e-3);
      const nextState = {
        ...s.projectState,
        calibration: { keyframes: [...prev, kf].sort((a, b) => a.t - b.t) },
      };
      persistLocalState(nextState);
      return { projectState: nextState };
    }),

  serializeProjectState: () => JSON.stringify(get().projectState ?? {}, null, 2),

  restoreProjectState: (jsonStr) => {
    const parsed = JSON.parse(jsonStr);
    persistLocalState(parsed);
    const datasetName = parsed?.source?.dataset as string | undefined;
    if (datasetName?.startsWith('demo-') && !get().tracks.length) {
      const form = datasetName.replace('demo-', '') as FormationName;
      if (['4-4-2', '4-3-3', '4-2-3-1', '3-5-2'].includes(form)) {
        const match = generateSyntheticMatch({
          formation: form,
          durationSec: parsed?.source?.fingerprint?.duration_sec ?? 30,
          fps: 10,
          occlusionRatio: 0.12,
          noiseM: 0.7,
          seed: 42,
        });
        const { metrics, enrichedTracks } = computeTacticalMetrics(match.tracks, match.frames, parsed);
        set({
          projectState: parsed,
          tracks: enrichedTracks,
          framesMeta: match.frames,
          metrics,
          playbackRate: parsed?.ui?.playback_rate ?? 1.0,
          labelMode: parsed?.ui?.label_mode ?? 'number',
        });
        return parsed;
      }
    }
    set({
      projectState: parsed,
      playbackRate: parsed?.ui?.playback_rate ?? 1.0,
      labelMode: parsed?.ui?.label_mode ?? 'number',
    });
    return parsed;
  },
}));
