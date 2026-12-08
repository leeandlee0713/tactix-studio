/** tactix.broadcast/1 — 90-minute broadcast analysis, delivered in chunks (shared/schemas/broadcast_chunk.schema.json). */

export const BROADCAST_SCHEMA = 'tactix.broadcast/1';

export type ShotType = 'MAIN_WIDE' | 'CLOSEUP' | 'LOW_ANGLE' | 'REPLAY' | 'OTHER';
export type ObsStatus = 'observed' | 'inferred';
export type Pt = [number, number];

export interface BroadcastPlayer {
  id: number;
  team: 'home' | 'away';
  role?: 'GK' | 'PLAYER';
  slot?: number;
  position?: string;
  jersey?: number;
  x: number;
  y: number;
  status: ObsStatus;
  confidence: number;
}

export interface BroadcastBall {
  x: number;
  y: number;
  status: ObsStatus;
  confidence: number;
}

export interface BroadcastFrame {
  t: number;
  period?: number;
  shot_type: ShotType;
  homography_confidence: number;
  fov_polygon: Pt[] | null;
  ball: BroadcastBall | null;
  players: BroadcastPlayer[];
}

export interface BroadcastChunk {
  schema: typeof BROADCAST_SCHEMA;
  chunk_idx: number;
  t_start: number;
  t_end: number;
  frames: BroadcastFrame[];
}

export interface ShotSegment {
  start: number;
  end: number;
  shot_type: ShotType;
}

export interface BroadcastEvent {
  t: number;
  label: string;
  kind?: string;
}

export interface BroadcastMeta {
  schema: typeof BROADCAST_SCHEMA;
  job_id: string;
  mode: 'broadcast_90m' | 'tactical_cam';
  title?: string;
  duration_sec: number;
  sample_fps: number;
  chunk_sec: number;
  n_chunks: number;
  chunks_ready?: number;
  periods: Array<{ period: number; start: number; end: number; home_attack_direction: 'ltr' | 'rtl' }>;
  segments: ShotSegment[];
  non_tactical_segments?: ShotSegment[];
  teams: Partial<Record<'home' | 'away', { name?: string; color?: string; formation?: string }>>;
  events?: BroadcastEvent[];
  summary?: { main_wide_ratio?: number; observed_ratio?: number; mean_homography_confidence?: number; imputer?: string };
}

/** Where chunks come from: the in-browser sample match, or a server job. */
export interface BroadcastSource {
  kind: 'mock' | 'server';
  getMeta(): Promise<BroadcastMeta>;
  /** wait=false: resolve null instead of waiting for a chunk that is still being analysed */
  getChunk(idx: number, wait?: boolean): Promise<BroadcastChunk | null>;
}

export const SHOT_LABEL_KO: Record<ShotType, string> = {
  MAIN_WIDE: '전술 화면',
  CLOSEUP: '클로즈업',
  LOW_ANGLE: '로우 앵글',
  REPLAY: '리플레이',
  OTHER: '기타 화면',
};
