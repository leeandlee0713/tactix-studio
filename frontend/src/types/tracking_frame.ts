/* AUTO-GENERATED FROM shared/schemas/tracking_frame.schema.json — DO NOT EDIT */

/**
 * One object in one frame. Doubles as the Parquet column contract for tracks/chunk_{n:04d}.parquet (SPEC 6.1). schema_version 2.0.0
 */
export interface TrackingRow {
  /**
   * Video time in seconds (PTS)
   */
  t: number;
  period: number;
  /**
   * Merged track id. Ball = -1
   */
  track_id: number;
  /**
   * Role slot (GK=0). Unassigned = -1
   */
  role_slot: number;
  /**
   * OCR jersey number this frame, -1 when unknown
   */
  jersey_num: number;
  cls: "player" | "goalkeeper" | "referee" | "ball";
  team: "home" | "away" | "none";
  /**
   * Raw pitch x (m), length direction 0..105
   */
  x: number;
  /**
   * Raw pitch y (m), width direction 0..68
   */
  y: number;
  px_x: number;
  px_y: number;
  conf: number;
  interpolated: boolean;
  airborne_suspected: boolean;
}
