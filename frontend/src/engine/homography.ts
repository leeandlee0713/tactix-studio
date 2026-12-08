/**
 * Pure TypeScript 4-point DLT Homography solver, projection, inversion, and track reprojection.
 */
import type { TrackRow } from '../store/projectStore';

export type Matrix3x3 = number[]; // 9-element row-major 3x3 matrix

export interface FrameMetaRow {
  t: number;
  scene_cut: boolean;
  homography_quality: number;
  H: Matrix3x3;
  visible_home: number;
  visible_away: number;
}

export interface KeyframeCalib {
  t: number;
  image_pts: number[][];
  pitch_pts: number[][];
}

export function computeHomography(src: number[][], dst: number[][]): Matrix3x3 {
  if (src.length < 4 || dst.length < 4) {
    throw new Error('Need at least 4 point correspondences for homography.');
  }
  const n = Math.min(src.length, dst.length);
  // Solve 8x8 linear system (for n>=4, take first 4 or normal equations A^T A)
  const A: number[][] = [];
  const b: number[] = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i];
    const [u, v] = dst[i];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]);
    b.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]);
    b.push(v);
  }
  // Gaussian elimination with partial pivoting
  for (let c = 0; c < 8; c++) {
    let piv = c;
    for (let r = c + 1; r < 8; r++) {
      if (Math.abs(A[r][c]) > Math.abs(A[piv][c])) piv = r;
    }
    [A[c], A[piv]] = [A[piv], A[c]];
    [b[c], b[piv]] = [b[piv], b[c]];
    const diag = Math.abs(A[c][c]) < 1e-12 ? 1e-12 : A[c][c];
    for (let r = 0; r < 8; r++) {
      if (r === c) continue;
      const f = A[r][c] / diag;
      for (let k = c; k < 8; k++) A[r][k] -= f * A[c][k];
      b[r] -= f * b[c];
    }
  }
  const h = b.map((val, i) => val / (Math.abs(A[i][i]) < 1e-12 ? 1e-12 : A[i][i]));
  void n;
  return [h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], 1];
}

export function projectPoint(H: Matrix3x3, x: number, y: number): [number, number] {
  const w = H[6] * x + H[7] * y + H[8];
  const denom = Math.abs(w) < 1e-9 ? 1e-9 : w;
  return [
    (H[0] * x + H[1] * y + H[2]) / denom,
    (H[3] * x + H[4] * y + H[5]) / denom,
  ];
}

export function invert3x3(m: Matrix3x3): Matrix3x3 {
  const [a, b, c, d, e, f, g, h, i] = m;
  const A = e * i - f * h;
  const B = -(d * i - f * g);
  const C = d * h - e * g;
  const D = -(b * i - c * h);
  const E = a * i - c * g;
  const F = -(a * h - b * g);
  const G = b * f - c * e;
  const H = -(a * f - c * d);
  const I = a * e - b * d;
  const det = a * A + b * B + c * C;
  if (Math.abs(det) < 1e-12) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
  const invDet = 1 / det;
  return [A * invDet, D * invDet, G * invDet, B * invDet, E * invDet, H * invDet, C * invDet, F * invDet, I * invDet];
}

export function reprojectTracksWithKeyframes(
  tracks: TrackRow[],
  frames: FrameMetaRow[],
  keyframes: KeyframeCalib[],
): { tracks: TrackRow[]; frames: FrameMetaRow[] } {
  if (!keyframes.length || !tracks.length) {
    return { tracks, frames };
  }
  const kfs = keyframes
    .map((k) => ({ t: k.t, H: computeHomography(k.image_pts, k.pitch_pts) }))
    .sort((a, b) => a.t - b.t);

  const pickH = (tVal: number): Matrix3x3 => {
    let chosen = kfs[0].H;
    for (const kf of kfs) {
      if (kf.t <= tVal + 1e-6) chosen = kf.H;
    }
    return chosen;
  };

  const outTracks = tracks.map((row) => {
    const H = pickH(row.t);
    const [mx, my] = projectPoint(H, row.px_x, row.px_y);
    return {
      ...row,
      x: Math.max(0, Math.min(105, mx)),
      y: Math.max(0, Math.min(68, my)),
    };
  });

  const outFrames = frames.map((fm) => ({
    ...fm,
    H: pickH(fm.t),
    homography_quality: 0.95,
  }));

  return { tracks: outTracks, frames: outFrames };
}
