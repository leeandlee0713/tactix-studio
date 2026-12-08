/* AUTO-GENERATED FROM shared/schemas/tactical_metrics.schema.json — DO NOT EDIT */

/**
 * Output of the analytics engine (SPEC 6.2).
 */
export interface TacticalMetrics {
  schema_version: string;
  segment: Segment;
  quality: Quality;
  possession: Possession;
  teams: {
    home: TeamMetrics;
    away: TeamMetrics;
  };
}
export interface Segment {
  label: string;
  start_sec: number;
  end_sec: number;
  periods: number[];
}
export interface Quality {
  valid_frame_ratio: number;
  mean_homography_quality: number;
  ball_detected_ratio: number;
}
export interface Possession {
  home_sec: number;
  away_sec: number;
  contested_sec: number;
  loose_sec: number;
  dead_sec: number;
}
export interface TeamMetrics {
  coverage: Coverage;
  formation: Formation;
  roles: Role[];
  player_avg_positions: PlayerAvg[];
  spacing: Spacing;
  ball_zone_time: BallZoneTime;
  attack_direction?: {
    [k: string]: "ltr" | "rtl";
  };
}
export interface Coverage {
  mean_visible_field_players: number;
  frames_used: number;
}
export interface Formation {
  overall?: FormationPhase;
  in_possession: FormationPhase;
  out_of_possession: FormationPhase;
}
export interface FormationPhase {
  string: string | null;
  lines: number | null;
  confidence: number | null;
  reason?: string;
}
export interface Role {
  slot: number;
  position: string;
  position_ko: string;
  line_group: number;
  avg_x: number;
  avg_y: number;
  in_poss: Point | null;
  out_poss: Point | null;
  occupants: Occupant[];
  confidence: number;
  observed_ratio?: number;
  default_number?: number;
}
export interface Point {
  x: number;
  y: number;
}
export interface Occupant {
  player_key: string;
  time_share: number;
}
export interface PlayerAvg {
  player_key: string;
  track_ids: number[];
  jersey_num: number | null;
  jersey_conf: number | null;
  label: string;
  name?: string;
  primary_position: string | null;
  free_role?: boolean;
  position_shares: {
    [k: string]: number;
  };
  line_group: number | null;
  avg_x: number;
  avg_y: number;
  in_poss_x: number | null;
  in_poss_y: number | null;
  out_poss_x: number | null;
  out_poss_y: number | null;
  visible_ratio: number;
}
export interface Spacing {
  in_possession: SpacingPhase;
  out_of_possession: SpacingPhase;
}
export interface SpacingPhase {
  team_width_m: number | null;
  team_length_m: number | null;
  horizontal_spacing_m: number | null;
  vertical_spacing_m: number | null;
  line_1_to_2_gap_m: number | null;
  line_2_to_3_gap_m: number | null;
  defensive_line_height_m: number | null;
  frames_used?: number;
  reason?: string;
}
export interface BallZoneTime {
  in_possession: ZoneBlock;
  out_of_possession_opponent_ball: ZoneBlock;
}
export interface ZoneBlock {
  thirds: {
    [k: string]: ZoneStat;
  };
  lanes: {
    [k: string]: ZoneStat;
  };
  zones18: {
    [k: string]: ZoneStat;
  };
  total_sec?: number;
  reason?: string;
}
export interface ZoneStat {
  sec: number;
  pct: number;
}
