/**
 * Broadcast main-camera model.
 *
 * A TV wide shot comes from one camera standing behind the near touchline that only rotates
 * (pan left/right, tilt up/down) and zooms. If we know where that camera stands, every pixel on the
 * grass maps to exactly one point on the pitch, and when the camera pans the mapping pans with it,
 * so players that stand still stay still on the board.
 *
 * Pitch coordinates follow the SPEC: x = length 0..105 (left -> right on screen), y = width 0..68
 * with y = 0 the far touchline (top of the picture) and y = 68 the near touchline.
 */
import { computeHomography, type Matrix3x3 } from './homography';

export const PITCH_L = 105;
export const PITCH_W = 68;

export interface CameraRig {
  /** Camera position along the length of the pitch (m). The main camera sits on the halfway line. */
  camX: number;
  /** Distance behind the near touchline (m). */
  dist: number;
  /** Height above the grass (m). */
  height: number;
}

export interface CameraPose {
  /** Focal length in full-resolution pixels (zoom). */
  f: number;
  /** Radians, positive = looking towards x = 105. */
  pan: number;
  /** Radians below the horizon. */
  tilt: number;
  /** Principal point (image centre) in full-resolution pixels. */
  cx: number;
  cy: number;
}

export const DEFAULT_RIG: CameraRig = { camX: 52.5, dist: 32, height: 21 };

type Vec3 = [number, number, number];

function axes(pose: CameraPose): { fwd: Vec3; right: Vec3; down: Vec3 } {
  const cp = Math.cos(pose.pan);
  const sp = Math.sin(pose.pan);
  const ct = Math.cos(pose.tilt);
  const st = Math.sin(pose.tilt);
  const fwd: Vec3 = [sp * ct, -cp * ct, -st];
  const right: Vec3 = [cp, sp, 0];
  // down = right x fwd
  const down: Vec3 = [
    right[1] * fwd[2] - right[2] * fwd[1],
    right[2] * fwd[0] - right[0] * fwd[2],
    right[0] * fwd[1] - right[1] * fwd[0],
  ];
  return { fwd, right, down };
}

function centre(rig: CameraRig): Vec3 {
  return [rig.camX, PITCH_W + rig.dist, rig.height];
}

/** Pixel -> point on the grass (z = 0). Returns null when the pixel looks above the horizon. */
export function pixelToGround(rig: CameraRig, pose: CameraPose, u: number, v: number, z = 0): [number, number] | null {
  const { fwd, right, down } = axes(pose);
  const du = u - pose.cx;
  const dv = v - pose.cy;
  const d: Vec3 = [
    fwd[0] * pose.f + right[0] * du + down[0] * dv,
    fwd[1] * pose.f + right[1] * du + down[1] * dv,
    fwd[2] * pose.f + right[2] * du + down[2] * dv,
  ];
  const C = centre(rig);
  if (d[2] >= -1e-9) return null;
  const s = (z - C[2]) / d[2];
  return [C[0] + s * d[0], C[1] + s * d[1]];
}

/** World point -> pixel. Returns null when the point is behind the camera. */
export function worldToPixel(rig: CameraRig, pose: CameraPose, x: number, y: number, z = 0): [number, number] | null {
  const { fwd, right, down } = axes(pose);
  const C = centre(rig);
  const d: Vec3 = [x - C[0], y - C[1], z - C[2]];
  const zc = d[0] * fwd[0] + d[1] * fwd[1] + d[2] * fwd[2];
  if (zc <= 1e-6) return null;
  const xr = d[0] * right[0] + d[1] * right[1] + d[2] * right[2];
  const yd = d[0] * down[0] + d[1] * down[1] + d[2] * down[2];
  return [pose.cx + (pose.f * xr) / zc, pose.cy + (pose.f * yd) / zc];
}

/** Image row of the horizon at the image centre column. */
export function horizonRow(pose: CameraPose): number {
  return pose.cy - pose.f * Math.tan(pose.tilt);
}

/**
 * Plain 3x3 homography (full-resolution pixels -> pitch metres) for this pose, built from four
 * grass pixels so the rest of the app (calibration, export, backend contract) keeps using `H`.
 */
export function homographyFromPose(rig: CameraRig, pose: CameraPose, width: number, height: number): Matrix3x3 | null {
  const hz = horizonRow(pose);
  const top = Math.max(hz + (height - hz) * 0.15, 0);
  const pts: number[][] = [
    [width * 0.05, top],
    [width * 0.95, top],
    [width * 0.95, height],
    [width * 0.05, height],
  ];
  const ground: number[][] = [];
  for (const [u, v] of pts) {
    const g = pixelToGround(rig, pose, u, v);
    if (!g) return null;
    ground.push(g);
  }
  return computeHomography(pts, ground);
}

/**
 * Pixel-to-pixel map between two poses of the same camera (pure rotation + zoom).
 * Used to carry a user's 4-point calibration from one moment to every other moment of the clip.
 */
export function imageToImage(rig: CameraRig, from: CameraPose, to: CameraPose, width: number, height: number): Matrix3x3 | null {
  const src: number[][] = [
    [width * 0.1, height * 0.2],
    [width * 0.9, height * 0.2],
    [width * 0.9, height * 0.95],
    [width * 0.1, height * 0.95],
  ];
  const dst: number[][] = [];
  for (const [u, v] of src) {
    // A far-away point along the ray behaves like a direction, which is all a rotation needs.
    const { fwd, right, down } = axes(from);
    const du = u - from.cx;
    const dv = v - from.cy;
    const dir: Vec3 = [
      fwd[0] * from.f + right[0] * du + down[0] * dv,
      fwd[1] * from.f + right[1] * du + down[1] * dv,
      fwd[2] * from.f + right[2] * du + down[2] * dv,
    ];
    const C = centre(rig);
    const far = 1e4 / Math.hypot(dir[0], dir[1], dir[2]);
    const p = worldToPixel(rig, to, C[0] + dir[0] * far, C[1] + dir[1] * far, C[2] + dir[2] * far);
    if (!p) return null;
    dst.push(p);
  }
  return computeHomography(src, dst);
}

/**
 * Solve pan and tilt so that the far touchline lands on the observed image line
 * `v = a + s * u` (full-resolution pixels). Two equations, two unknowns, damped Gauss-Newton.
 */
export function solvePanTilt(
  rig: CameraRig,
  f: number,
  cx: number,
  cy: number,
  width: number,
  line: { a: number; s: number },
  init?: { pan: number; tilt: number },
): { pan: number; tilt: number; ok: boolean } {
  // Tilt that puts the far touchline on its observed row when looking straight across.
  const vC = line.a + line.s * cx;
  const tilt0 = Math.atan2(rig.height, rig.dist + PITCH_W) - Math.atan2(vC - cy, f);
  const starts: Array<{ pan: number; tilt: number }> = [];
  if (init) starts.push(init);
  starts.push({ pan: init?.pan ?? 0, tilt: tilt0 }, { pan: 0, tilt: tilt0 }, { pan: 0.35, tilt: tilt0 }, { pan: -0.35, tilt: tilt0 });
  let fallback = { pan: starts[0].pan, tilt: starts[0].tilt, ok: false };
  for (const st of starts) {
    const r = solvePanTiltFrom(rig, f, cx, cy, width, line, st);
    if (r.ok && Math.abs(r.pan) < 1.25 && r.tilt > 0.005 && r.tilt < 1.3) return r;
    fallback = r;
  }
  return { ...fallback, ok: false };
}

function solvePanTiltFrom(
  rig: CameraRig,
  f: number,
  cx: number,
  cy: number,
  width: number,
  line: { a: number; s: number },
  init: { pan: number; tilt: number },
): { pan: number; tilt: number; ok: boolean } {
  const us = [cx - width * 0.3, cx + width * 0.3];
  const obs = us.map((u) => [u, line.a + line.s * u]);
  let pan = init.pan;
  let tilt = init.tilt;

  const residual = (p: number, t: number): [number, number] | null => {
    const pose: CameraPose = { f, pan: p, tilt: t, cx, cy };
    const out: number[] = [];
    for (const [u, v] of obs) {
      const g = pixelToGround(rig, pose, u, v);
      if (!g) return null;
      // Reproject the observed pixel's ground point onto the y = 0 line and measure in pixels.
      const back = worldToPixel(rig, pose, g[0], 0);
      if (!back) return null;
      out.push(back[1] - v);
    }
    return [out[0], out[1]];
  };

  for (let it = 0; it < 30; it++) {
    const r = residual(pan, tilt);
    if (!r) {
      tilt += 0.02;
      continue;
    }
    if (Math.abs(r[0]) + Math.abs(r[1]) < 0.05) return { pan, tilt, ok: true };
    const e = 1e-4;
    const rp = residual(pan + e, tilt);
    const rt = residual(pan, tilt + e);
    if (!rp || !rt) {
      tilt += 0.01;
      continue;
    }
    const J = [
      [(rp[0] - r[0]) / e, (rt[0] - r[0]) / e],
      [(rp[1] - r[1]) / e, (rt[1] - r[1]) / e],
    ];
    const det = J[0][0] * J[1][1] - J[0][1] * J[1][0];
    if (Math.abs(det) < 1e-9) break;
    let dPan = (J[1][1] * r[0] - J[0][1] * r[1]) / det;
    let dTilt = (-J[1][0] * r[0] + J[0][0] * r[1]) / det;
    const lim = 0.15;
    dPan = Math.max(-lim, Math.min(lim, dPan));
    dTilt = Math.max(-lim, Math.min(lim, dTilt));
    pan -= dPan;
    tilt -= dTilt;
  }
  const r = residual(pan, tilt);
  return { pan, tilt, ok: !!r && Math.abs(r[0]) + Math.abs(r[1]) < 2 };
}
