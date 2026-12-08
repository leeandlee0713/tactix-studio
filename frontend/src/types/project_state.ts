/* AUTO-GENERATED FROM shared/schemas/project_state.schema.json — DO NOT EDIT */

/**
 * @minItems 2
 * @maxItems 2
 */
export type Pt2 = [number, number];

/**
 * Lightweight, portable project file (SPEC 6.3). All manual work must live here.
 */
export interface ProjectState {
  schema_version: string;
  project_id: string;
  source: Source;
  pitch: {
    length_m: number;
    width_m: number;
  };
  periods: Period[];
  calibration: {
    keyframes: Keyframe[];
  };
  teams: {
    home: TeamInfo;
    away: TeamInfo;
  };
  roster: RosterEntry[];
  id_merges: IdMerge[];
  telestration_layers: Layer[];
  ui: {
    board_overlays: string[];
    playback_rate: number;
    label_mode?: "number" | "position" | "name";
  };
  artifacts: {
    tracks_dir: string;
    metrics: string;
    job_id?: string | null;
  };
}
export interface Source {
  type: "youtube" | "local" | "dataset";
  youtube: YoutubeSource | null;
  local: LocalSource | null;
  dataset?: string | null;
  fingerprint: Fingerprint;
}
export interface YoutubeSource {
  video_id: string;
  start_sec: number;
  end_sec: number;
  format_id?: string | null;
}
export interface LocalSource {
  filename: string;
  path_hint?: string | null;
}
export interface Fingerprint {
  duration_sec: number;
  fps: number;
  width: number;
  height: number;
  sha256: string | null;
}
export interface Period {
  period: number;
  start_sec: number;
  end_sec: number;
  home_attack_direction: "ltr" | "rtl";
}
export interface Keyframe {
  t: number;
  /**
   * @minItems 4
   */
  image_pts: [Pt2, Pt2, Pt2, Pt2, ...Pt2[]];
  /**
   * @minItems 4
   */
  pitch_pts: [Pt2, Pt2, Pt2, Pt2, ...Pt2[]];
}
export interface TeamInfo {
  name: string;
  color: string;
}
export interface RosterEntry {
  player_key: string;
  track_ids: number[];
  team: "home" | "away";
  number: number | null;
  number_source: "ocr" | "user" | "default" | "dataset";
  name: string;
  position_override: string | null;
}
export interface IdMerge {
  into: number;
  /**
   * @minItems 1
   */
  from: [number, ...number[]];
  t: number;
}
export interface Layer {
  id: string;
  type: "ring" | "spotlight" | "pitch_text" | "distance_line" | "block_line" | "polygon" | "arrow" | "freeze";
  t_start: number;
  t_end: number;
  target?: {
    track_id?: number;
    track_ids?: number[];
  };
  anchor?: PitchPoint;
  points?: PitchPoint[];
  text?: string;
  style: {
    color?: string;
    width?: number;
    opacity?: number;
    radius_m?: number;
    font_size?: number;
    dashed?: boolean;
  };
}
export interface PitchPoint {
  x: number;
  y: number;
}
