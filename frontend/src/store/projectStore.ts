import { create } from 'zustand';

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

interface ProjectStore {
  jobId: string | null;
  jobStatus: any | null;
  projectState: any | null;
  metrics: any | null;
  tracks: TrackRow[];
  currentTime: number;
  duration: number;
  playing: boolean;
  playbackRate: number;
  loopRange: [number, number] | null;
  freezeFrame: boolean;
  labelMode: LabelMode;
  overlays: Record<BoardOverlay, boolean>;
  selectedTeam: 'home' | 'away';

  setJobLoaded: (jobId: string, metrics: any, projectState: any, tracks: TrackRow[]) => void;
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
  addCalibrationKeyframe: (kf: { t: number; image_pts: number[][]; pitch_pts: number[][] }) => void;
  serializeProjectState: () => string;
  restoreProjectState: (jsonStr: string) => any;
}

export const useProjectStore = create<ProjectStore>((set, get) => ({
  jobId: null,
  jobStatus: null,
  projectState: null,
  metrics: null,
  tracks: [],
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

  setJobLoaded: (jobId, metrics, projectState, tracks) => {
    const dur = metrics?.segment?.end_sec ?? projectState?.source?.fingerprint?.duration_sec ?? 30;
    set({
      jobId,
      metrics,
      projectState,
      tracks,
      currentTime: metrics?.segment?.start_sec ?? 0,
      duration: Math.max(1, dur),
      playing: false,
    });
  },

  setJobStatus: (jobStatus) => set({ jobStatus }),
  setMetrics: (metrics) => set({ metrics }),
  setProjectState: (projectState) => set({ projectState }),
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
    set((s) => ({
      playbackRate,
      projectState: s.projectState
        ? { ...s.projectState, ui: { ...s.projectState.ui, playback_rate: playbackRate } }
        : s.projectState,
    })),
  setLoopRange: (loopRange) => set({ loopRange }),
  setFreezeFrame: (freezeFrame) => set({ freezeFrame }),
  setLabelMode: (labelMode) =>
    set((s) => ({
      labelMode,
      projectState: s.projectState
        ? { ...s.projectState, ui: { ...s.projectState.ui, label_mode: labelMode } }
        : s.projectState,
    })),
  toggleOverlay: (key) =>
    set((s) => ({
      overlays: { ...s.overlays, [key]: !s.overlays[key] },
    })),
  setSelectedTeam: (selectedTeam) => set({ selectedTeam }),

  addTelestrationLayer: (layer) =>
    set((s) => ({
      projectState: s.projectState
        ? {
            ...s.projectState,
            telestration_layers: [...(s.projectState.telestration_layers ?? []), layer],
          }
        : s.projectState,
    })),

  removeTelestrationLayer: (id) =>
    set((s) => ({
      projectState: s.projectState
        ? {
            ...s.projectState,
            telestration_layers: (s.projectState.telestration_layers ?? []).filter((l: any) => l.id !== id),
          }
        : s.projectState,
    })),

  addCalibrationKeyframe: (kf) =>
    set((s) => {
      if (!s.projectState) return s;
      const prev = (s.projectState.calibration?.keyframes ?? []).filter((k: any) => Math.abs(k.t - kf.t) > 1e-3);
      return {
        projectState: {
          ...s.projectState,
          calibration: { keyframes: [...prev, kf].sort((a, b) => a.t - b.t) },
        },
      };
    }),

  serializeProjectState: () => JSON.stringify(get().projectState ?? {}, null, 2),

  restoreProjectState: (jsonStr) => {
    const parsed = JSON.parse(jsonStr);
    set({
      projectState: parsed,
      playbackRate: parsed?.ui?.playback_rate ?? 1.0,
      labelMode: parsed?.ui?.label_mode ?? 'number',
    });
    return parsed;
  },
}));
