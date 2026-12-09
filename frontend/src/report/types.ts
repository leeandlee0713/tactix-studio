/**
 * tactix.report/1 (shared/schemas/tactix_report.schema.json).
 * Pitch coordinates are 0..100 in the analysed team's frame: x = own goal (0) -> opponent goal (100),
 * y = left (0) -> right (100) touchline as the team faces the attack.
 */

export type CameraType = 'tactical_cam' | 'broadcast';
export type Channel = 'L' | 'LHS' | 'C' | 'RHS' | 'R';
export type Point = [number, number];

export interface ReportMeta {
  team_name: string;
  opponent: string;
  video_source: string;
  camera_type: CameraType;
  analyzed_minutes: number;
  avg_observed_players: number;
  team_color?: string;
  opponent_color?: string;
  match_date?: string;
  notes?: string;
}

export interface SlotHub {
  slot: string;
  role_label: string;
  centrality_note: string;
  involvement_pct?: number;
}

export interface Layer1Identity {
  tactical_axes: { control_chaos: number; high_deep: number; quadrant_label: string };
  block_metrics: {
    avg_defensive_line_m: number;
    vertical_compactness_m: number;
    horizontal_width_m: number;
    channel_usage_pct: [number, number, number, number, number];
  };
  slot_hubs: SlotHub[];
  executive_summary: string[];
}

export interface ShapePlayer {
  slot: string;
  x: number;
  y: number;
  channel: Channel;
  observed_ratio: number;
}

export interface AvgShape {
  closest_formation: string;
  formation_distance_m?: number;
  detail_positioning_text: string;
  sample_frames: number;
  players: ShapePlayer[];
}

export const SHAPE_KEYS = [
  'in_possession_all',
  'out_of_possession_all',
  'rest_defense',
  'rest_attack',
  'first_third_all',
  'middle_third_all',
  'final_third_all',
  'in_poss_first_third',
  'in_poss_middle_third',
  'in_poss_final_third',
  'out_poss_final_third_high',
  'out_poss_middle_third_mid',
  'out_poss_first_third_low',
] as const;
export type ShapeKey = (typeof SHAPE_KEYS)[number];

export interface AnimPlayer {
  id: string;
  x: number;
  y: number;
  status: 'observed' | 'inferred';
}

export interface AnimFrame {
  t: number;
  ball: Point | null;
  home: AnimPlayer[];
  away: AnimPlayer[];
}

export interface Annotation {
  from_t: number;
  to_t: number;
  type: 'pass' | 'run' | 'press_zone';
  coords: Point[];
  label?: string;
}

export interface PatternAnimation {
  fps: number;
  duration_sec: number;
  frames: AnimFrame[];
  annotations: Annotation[];
}

export interface Pattern {
  id: string;
  title: string;
  frequency_count: number;
  frequency_pct: number;
  tactical_description: string;
  timestamps: string[];
  keyframe_image?: string;
  animation: PatternAnimation;
}

export const PATTERN_KEYS = [
  'build_up_first_third',
  'progression_middle_third',
  'final_third_attack',
  'high_press_triggers',
  'mid_block_control',
  'low_block_defense',
  'transition_a2d',
  'transition_d2a',
  'set_pieces',
] as const;
export type PatternKey = (typeof PATTERN_KEYS)[number];

export interface TactixReport {
  schema: 'tactix.report/1' | 'tactix.raw/1';
  generated_by?: string;
  meta: ReportMeta;
  layer1_identity: Layer1Identity;
  layer2_avg_shapes: Record<ShapeKey, AvgShape>;
  layer3_patterns: Record<PatternKey, Pattern[]>;
}

export const SHAPE_LABEL: Record<ShapeKey, string> = {
  in_possession_all: '공격 시 전체',
  out_of_possession_all: '수비 시 전체',
  rest_defense: '레스트 디펜스',
  rest_attack: '역습 대기',
  first_third_all: '수비 1/3',
  middle_third_all: '중앙 1/3',
  final_third_all: '공격 1/3',
  in_poss_first_third: '공격 · 수비 1/3',
  in_poss_middle_third: '공격 · 중앙 1/3',
  in_poss_final_third: '공격 · 공격 1/3',
  out_poss_final_third_high: '수비 · 높은 압박',
  out_poss_middle_third_mid: '수비 · 중블록',
  out_poss_first_third_low: '수비 · 낮은 블록',
};

export const SHAPE_HINT: Record<ShapeKey, string> = {
  in_possession_all: '우리 공일 때 전체 평균',
  out_of_possession_all: '상대 공일 때 전체 평균',
  rest_defense: '공격 중 공 뒤에 남는 선수',
  rest_attack: '수비 중 공보다 앞에 남는 선수',
  first_third_all: '공이 우리 진영 1/3에 있을 때',
  middle_third_all: '공이 중앙 1/3에 있을 때',
  final_third_all: '공이 상대 진영 1/3에 있을 때',
  in_poss_first_third: '빌드업',
  in_poss_middle_third: '중원 전진',
  in_poss_final_third: '마무리 단계',
  out_poss_final_third_high: '상대 진영에서 압박',
  out_poss_middle_third_mid: '중앙에서 블록',
  out_poss_first_third_low: '우리 박스 앞 수비',
};

export const PATTERN_LABEL: Record<PatternKey, string> = {
  build_up_first_third: '빌드업',
  progression_middle_third: '중원 전진',
  final_third_attack: '공격 1/3 마무리',
  high_press_triggers: '전방 압박',
  mid_block_control: '중블록',
  low_block_defense: '낮은 블록',
  transition_a2d: '공→수 전환',
  transition_d2a: '수→공 전환',
  set_pieces: '세트피스',
};

export const CHANNELS: Channel[] = ['L', 'LHS', 'C', 'RHS', 'R'];
export const CHANNEL_KO: Record<Channel, string> = {
  L: '왼쪽 측면',
  LHS: '왼쪽 하프스페이스',
  C: '중앙',
  RHS: '오른쪽 하프스페이스',
  R: '오른쪽 측면',
};
/** Channel edges as % of the pitch width (13.84 / 24.84 / 43.16 / 54.16 m of 68 m). */
export const CHANNEL_EDGES_PCT = [13.84, 24.84, 43.16, 54.16].map((m) => (m / 68) * 100);
