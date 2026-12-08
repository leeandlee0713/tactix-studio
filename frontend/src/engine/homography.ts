/**
 * Pure TypeScript 4-point DLT Homography solver, projection, inversion, and track reprojection.
 */
import type { TrackRow } from '../store/projectStore';
import { imageToImage } from './camera';

export type Matrix3x3 = number[]; // 9-element row-major 3x3 matrix

export interface FrameMetaRow {
  t: number;
  scene_cut: boolean;
  homography_quality: number;
  H: Matrix3x3;
  visible_home: number;
  visible_away: number;
  /** Broadcast camera pose for this frame (browser analysis only), used to carry calibration across pans. */
  cam?: { f: number; pan: number; tilt: number; cx: number; cy: number; camX: number; dist: number; height: number };
}

export interface KeyframeCalib {
  t: number;
  image_pts: number[][];
  pitch_pts: number[][];
}

export function computeHomography(src: number[][], dst: number[][]): Matrix3x3 {
  const n = Math.min(src.length, dst.length);
  if (n < 4) {
    throw new Error('Need at least 4 point correspondences for homography.');
  }
  // Hartley normalisation keeps the least-squares system well conditioned for pixel coordinates.
  const norm = (pts: number[][]): Matrix3x3 => {
    let mx = 0;
    let my = 0;
    for (let i = 0; i < n; i++) {
      mx += pts[i][0];
      my += pts[i][1];
    }
    mx /= n;
    my /= n;
    let d = 0;
    for (let i = 0; i < n; i++) d += Math.hypot(pts[i][0] - mx, pts[i][1] - my);
    const s = d > 1e-12 ? (Math.SQRT2 * n) / d : 1;
    return [s, 0, -s * mx, 0, s, -s * my, 0, 0, 1];
  };
  const Ts = norm(src);
  const Td = norm(dst);
  const A: number[][] = [];
  const b: number[] = [];
  for (let i = 0; i < n; i++) {
    const [x, y] = projectPoint(Ts, src[i][0], src[i][1]);
    const [u, v] = projectPoint(Td, dst[i][0], dst[i][1]);
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y]);
    b.push(u);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y]);
    b.push(v);
  }
  // Normal equations (exact for 4 points, least squares for more)
  const N: number[][] = Array.from({ length: 8 }, () => new Array(8).fill(0));
  const r: number[] = new Array(8).fill(0);
  for (let k = 0; k < A.length; k++) {
    for (let i = 0; i < 8; i++) {
      r[i] += A[k][i] * b[k];
      for (let j = 0; j < 8; j++) N[i][j] += A[k][i] * A[k][j];
    }
  }
  // Gaussian elimination with partial pivoting
  for (let c = 0; c < 8; c++) {
    let piv = c;
    for (let rr = c + 1; rr < 8; rr++) if (Math.abs(N[rr][c]) > Math.abs(N[piv][c])) piv = rr;
    [N[c], N[piv]] = [N[piv], N[c]];
    [r[c], r[piv]] = [r[piv], r[c]];
    const diag = Math.abs(N[c][c]) < 1e-12 ? 1e-12 : N[c][c];
    for (let rr = 0; rr < 8; rr++) {
      if (rr === c) continue;
      const f = N[rr][c] / diag;
      for (let k = c; k < 8; k++) N[rr][k] -= f * N[c][k];
      r[rr] -= f * r[c];
    }
  }
  const h = r.map((val, i) => val / (Math.abs(N[i][i]) < 1e-12 ? 1e-12 : N[i][i]));
  const Hn: Matrix3x3 = [h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], 1];
  // H = Td^-1 * Hn * Ts
  const H = multiply3x3(multiply3x3(invert3x3(Td), Hn), Ts);
  const s9 = Math.abs(H[8]) > 1e-12 ? H[8] : 1e-12;
  return H.map((v) => v / s9);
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

  // Nearest keyframe in time (before or after)
  const pickKf = (tVal: number) => {
    let best = kfs[0];
    for (const kf of kfs) if (Math.abs(kf.t - tVal) < Math.abs(best.t - tVal)) best = kf;
    return best;
  };
  const frameAt = (tVal: number): FrameMetaRow | undefined => {
    let best: FrameMetaRow | undefined;
    for (const f of frames) if (!best || Math.abs(f.t - tVal) < Math.abs(best.t - tVal)) best = f;
    return best;
  };
  const hasCam = frames.some((f) => f.cam);
  const width = (frames.find((f) => f.cam)?.cam?.cx ?? 640) * 2;
  const height = (frames.find((f) => f.cam)?.cam?.cy ?? 360) * 2;

  // When the camera pose of each frame is known, carry the keyframe through the camera motion:
  // pixel at t -> same direction in the keyframe's picture -> pitch. Otherwise use the keyframe as is.
  const hCache = new Map<number, Matrix3x3>();
  const pickH = (tVal: number): Matrix3x3 => {
    const cached = hCache.get(tVal);
    if (cached) return cached;
    const kf = pickKf(tVal);
    let H = kf.H;
    if (hasCam) {
      const fNow = frameAt(tVal);
      const fKf = frameAt(kf.t);
      if (fNow?.cam && fKf?.cam && fNow.cam && fNow !== fKf) {
        const rig = { camX: fNow.cam.camX, dist: fNow.cam.dist, height: fNow.cam.height };
        const M = imageToImage(rig, fNow.cam, fKf.cam, width, height);
        if (M) H = multiply3x3(kf.H, M);
      }
    }
    hCache.set(tVal, H);
    return H;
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
    homography_quality: fm.scene_cut ? fm.homography_quality : 0.95,
  }));

  return { tracks: outTracks, frames: outFrames };
}

export function multiply3x3(a: Matrix3x3, b: Matrix3x3): Matrix3x3 {
  const out = new Array(9).fill(0);
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 3; c++) {
      out[r * 3 + c] = a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c];
    }
  }
  return out;
}

/** Frame metadata nearest to time t (or undefined). */
export function frameMetaAt(frames: FrameMetaRow[], t: number): FrameMetaRow | undefined {
  let lo = 0;
  let hi = frames.length - 1;
  if (hi < 0) return undefined;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t < t) lo = mid + 1;
    else hi = mid;
  }
  const a = frames[Math.max(0, lo - 1)];
  const b = frames[lo];
  return Math.abs(a.t - t) <= Math.abs(b.t - t) ? a : b;
}
