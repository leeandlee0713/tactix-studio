/**
 * Browser video analysis core (no DOM): turns sampled RGBA frames of a TV wide shot into
 * pitch-coordinate tracks.
 *
 * Pipeline per sampled frame
 *   1. Grass mask, and per column the top edge of the pitch, so crowd, ad boards and the score
 *      overlay above the pitch are ignored.
 *   2. Far touchline: the first white line under that edge, fitted with RANSAC.
 *   3. Players: non-grass blobs on the pitch after thin white pitch lines are removed. Shirt colour
 *      is read from the upper body only. Ball: small bright round blobs.
 *   4. Camera motion between samples (shift of the grass texture), used when the touchline is out of
 *      the picture.
 * After all frames
 *   5. Camera pose per frame (pan, tilt, zoom) from the touchline and player heights, smoothed in time,
 *      so a camera pan no longer drags every player across the board.
 *   6. Team colours (k-means on shirt colour, referees and odd colours set aside), tracking with
 *      gating, short-track removal, gap filling and smoothing.
 */
import type { TrackRow } from '../store/projectStore';
import {
  type CameraPose,
  type CameraRig,
  DEFAULT_RIG,
  homographyFromPose,
  PITCH_L,
  PITCH_W,
  pixelToGround,
  solvePanTilt,
  worldToPixel,
} from './camera';
import type { FrameMetaRow } from './homography';

export interface FrameBlob {
  /** Foot point, full-resolution pixels. */
  footU: number;
  footV: number;
  /** Body height in full-resolution pixels (0 when the top is cut by the pitch edge). */
  heightPx: number;
  /** Upper-body colour (RGB 0..255). */
  rgb: [number, number, number];
}

export interface FrameObservation {
  t: number;
  /** Share of grass in the whole picture. */
  grassRatio: number;
  /** Not a usable wide shot: close-up, replay graphic, crowd. */
  unusable: boolean;
  /** The picture switched to another shot since the previous sample. */
  cut: boolean;
  /** Far touchline in full-resolution pixels `v = a + s * u`, or null when not in the picture. */
  touchline: { a: number; s: number; inliers: number } | null;
  /** Camera shift from the previous sample in full-resolution pixels (image content moved by dx, dy). */
  shift: { dx: number; dy: number; score: number } | null;
  players: FrameBlob[];
  balls: Array<{ u: number; v: number }>;
  /** Sample of pitch-marking pixels (full-resolution), used to check the camera fit against the real pitch. */
  linePts: Array<[number, number]>;
}

export interface VisionOptions {
  rig?: CameraRig;
  /** Analysis width in pixels. Higher finds far players better and costs more time. */
  analysisWidth?: number;
}

function isGrassPx(r: number, g: number, b: number): boolean {
  // Green dominant, not too dark, not grey. Works for sunlit and shaded turf.
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  if (max < 35) return false;
  if (g < r || g < b * 0.95) return false;
  const sat = (max - min) / max;
  return sat > 0.16;
}

function isWhitePx(r: number, g: number, b: number): boolean {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  return min > 150 && max - min < 60;
}

/** RANSAC line fit v = a + s*u on points; returns null when there is no clear line. */
function ransacLine(pts: Array<[number, number]>, tol: number, minInliers: number): { a: number; s: number; inliers: number } | null {
  if (pts.length < minInliers) return null;
  let best: { a: number; s: number; inliers: number } | null = null;
  // deterministic pseudo-random sequence so results are repeatable
  let seed = 12345;
  const rnd = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };
  for (let it = 0; it < 160; it++) {
    const p = pts[Math.floor(rnd() * pts.length)];
    const q = pts[Math.floor(rnd() * pts.length)];
    if (Math.abs(q[0] - p[0]) < pts.length * 0.15) continue;
    const s = (q[1] - p[1]) / (q[0] - p[0]);
    if (Math.abs(s) > 0.6) continue;
    const a = p[1] - s * p[0];
    let n = 0;
    for (const r of pts) if (Math.abs(r[1] - (a + s * r[0])) <= tol) n++;
    if (!best || n > best.inliers) best = { a, s, inliers: n };
  }
  if (!best || best.inliers < minInliers) return null;
  // least-squares refine on inliers
  let su = 0;
  let sv = 0;
  let suu = 0;
  let suv = 0;
  let n = 0;
  for (const r of pts) {
    if (Math.abs(r[1] - (best.a + best.s * r[0])) > tol) continue;
    su += r[0];
    sv += r[1];
    suu += r[0] * r[0];
    suv += r[0] * r[1];
    n++;
  }
  const den = n * suu - su * su;
  if (n >= 2 && Math.abs(den) > 1e-9) {
    const s = (n * suv - su * sv) / den;
    const a = (sv - s * su) / n;
    return { a, s, inliers: n };
  }
  return best;
}

/** Analyse one RGBA frame at analysis resolution. `scale` converts analysis px -> full-res px. */
export function analyseFrame(
  data: Uint8ClampedArray,
  w: number,
  h: number,
  scale: number,
  t: number,
  prevGray: Float32Array | null,
  debug?: { top?: Int32Array; tlPts?: Array<[number, number]>; edgeCols?: number },
): { obs: FrameObservation; gray: Float32Array } {
  const n = w * h;
  const grass = new Uint8Array(n);
  const white = new Uint8Array(n);
  let grassCnt = 0;
  for (let i = 0; i < n; i++) {
    const p = i * 4;
    const r = data[p];
    const g = data[p + 1];
    const b = data[p + 2];
    if (isGrassPx(r, g, b)) {
      grass[i] = 1;
      grassCnt++;
    } else if (isWhitePx(r, g, b)) {
      white[i] = 1;
    }
  }
  const grassRatio = grassCnt / n;

  // 1. Top edge of the pitch per column: first row that starts a mostly-grass run.
  const run = Math.max(4, Math.round(h * 0.02));
  const topRaw = new Int32Array(w).fill(h);
  const gapAllow = Math.round(h * 0.06);
  for (let x = 0; x < w; x++) {
    // Walk up from the bottom while the column stays mostly grass (short interruptions = players, lines).
    let cnt = 0;
    let lastGood = -1;
    for (let y = h - 1; y >= 0; y--) {
      cnt += grass[y * w + x];
      if (y + run < h) cnt -= grass[(y + run) * w + x];
      if (y + run > h) continue;
      if (cnt >= run * 0.6) lastGood = y;
      else if (lastGood >= 0 && lastGood - y > gapAllow) break;
      else if (lastGood < 0 && h - y > h * 0.5) break;
    }
    if (lastGood >= 0) topRaw[x] = lastGood;
  }
  // median filter across columns so players standing on the edge do not punch holes
  const top = new Int32Array(w);
  const k = 7;
  const buf: number[] = [];
  for (let x = 0; x < w; x++) {
    buf.length = 0;
    for (let j = Math.max(0, x - k); j <= Math.min(w - 1, x + k); j++) buf.push(topRaw[j]);
    buf.sort((a, b) => a - b);
    top[x] = buf[buf.length >> 1];
  }

  // 2. Far touchline: first white pixel below the pitch edge, only where the edge is in the picture.
  const tlPts: Array<[number, number]> = [];
  let edgeVisibleCols = 0;
  for (let x = 0; x < w; x++) {
    const y0 = top[x];
    if (y0 <= 1 || y0 >= h * 0.85) continue;
    edgeVisibleCols++;
    const yMax = Math.min(h - 1, y0 + Math.round(h * 0.08));
    for (let y = y0; y <= yMax; y++) {
      const p = (y * w + x) * 4;
      const lum = data[p] + data[p + 1] + data[p + 2];
      // white or clearly brighter than the grass right below
      const below = ((Math.min(h - 1, y + 3) * w + x) * 4) | 0;
      const lumBelow = data[below] + data[below + 1] + data[below + 2];
      const lineColour = white[y * w + x] || (lum > lumBelow + 90 && Math.max(data[p], data[p + 1], data[p + 2]) - Math.min(data[p], data[p + 1], data[p + 2]) < 70);
      // A touchline has run-off grass above it; the outer edge of the grass does not.
      const grassAbove = y - 1 > y0 && (grass[(y - 1) * w + x] || grass[(y - 2) * w + x]);
      if (lineColour && !grassAbove) continue;
      if (lineColour) {
        tlPts.push([x, y + 0.5]);
        break;
      }
    }
  }
  if (debug) {
    debug.top = top;
    debug.tlPts = tlPts;
    debug.edgeCols = edgeVisibleCols;
  }
  let touchline: FrameObservation['touchline'] = null;
  if (edgeVisibleCols > w * 0.35) {
    let fit = ransacLine(tlPts, 1.6, Math.round(w * 0.15));
    if (fit) {
      // Near a corner the goal line is visible too. It looks steeper than the touchline, so fit a
      // second line on the leftover points and keep the flatter one.
      const f0 = fit;
      const rest = tlPts.filter((p) => Math.abs(p[1] - (f0.a + f0.s * p[0])) > 1.6);
      const fit2 = ransacLine(rest, 1.6, Math.round(w * 0.15));
      if (fit2 && Math.abs(fit2.s) < Math.abs(fit.s)) fit = fit2;
      touchline = { a: fit.a * scale, s: fit.s, inliers: fit.inliers };
    }
  }

  // 3. Foreground on the pitch. Thin white lines are removed with a 3x3 opening of the white mask.
  const fg = new Uint8Array(n);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (y < top[x] || grass[i]) continue;
      fg[i] = 1;
    }
  }
  // A white pixel belongs to a pitch line when grass is close on both sides across the line.
  // Shirts and shorts are wider than that, so they survive.
  const lineLike = new Uint8Array(n);
  const R = 2;
  for (let y = R; y < h - R; y++) {
    for (let x = R; x < w - R; x++) {
      const i = y * w + x;
      if (!white[i]) continue;
      let up = 0;
      let dn = 0;
      let lf = 0;
      let rt = 0;
      for (let d = 1; d <= R; d++) {
        up |= grass[i - d * w];
        dn |= grass[i + d * w];
        lf |= grass[i - d];
        rt |= grass[i + d];
      }
      if ((up && dn) || (lf && rt)) lineLike[i] = 1;
    }
  }
  const ballCand: Array<{ u: number; v: number }> = [];
  // small bright round blobs inside grass = ball candidates (found before lines are removed)
  {
    const seen = new Uint8Array(n);
    const q = new Int32Array(64);
    for (let y = 1; y < h - 1; y++) {
      for (let x = 1; x < w - 1; x++) {
        const s = y * w + x;
        if (!white[s] || seen[s] || y < top[x]) continue;
        let head = 0;
        let tail = 0;
        q[tail++] = s;
        seen[s] = 1;
        let minX = x;
        let maxX = x;
        let minY = y;
        let maxY = y;
        let big = false;
        while (head < tail) {
          const id = q[head++];
          const cx = id % w;
          const cy = (id / w) | 0;
          if (cx < minX) minX = cx;
          if (cx > maxX) maxX = cx;
          if (cy < minY) minY = cy;
          if (cy > maxY) maxY = cy;
          for (const nb of [id - 1, id + 1, id - w, id + w]) {
            if (nb < 0 || nb >= n || seen[nb] || !white[nb]) continue;
            seen[nb] = 1;
            if (tail < q.length) q[tail++] = nb;
            else big = true;
          }
        }
        const bw = maxX - minX + 1;
        const bh = maxY - minY + 1;
        if (big || bw > 6 || bh > 6 || tail < 2) continue;
        // must be surrounded by grass (not part of a player or a line)
        let ring = 0;
        let ringGrass = 0;
        for (let xx = minX - 2; xx <= maxX + 2; xx++) {
          for (const yy of [minY - 2, maxY + 2]) {
            if (xx < 0 || yy < 0 || xx >= w || yy >= h) continue;
            ring++;
            ringGrass += grass[yy * w + xx];
          }
        }
        if (ring && ringGrass / ring > 0.75) ballCand.push({ u: ((minX + maxX + 1) / 2) * scale, v: ((minY + maxY + 1) / 2) * scale });
      }
    }
  }
  const linePts: Array<[number, number]> = [];
  {
    let total = 0;
    for (let i = 0; i < n; i++) if (lineLike[i]) total++;
    const stride = Math.max(1, Math.floor(total / 300));
    let k2 = 0;
    for (let i = 0; i < n; i++) {
      if (!lineLike[i]) continue;
      fg[i] = 0;
      const x = i % w;
      const y = (i / w) | 0;
      if (y <= top[x] + 1) continue;
      if (k2++ % stride === 0) linePts.push([(x + 0.5) * scale, (y + 0.5) * scale]);
    }
  }

  // Connected components of the foreground
  const label = new Int32Array(n);
  const q = new Int32Array(n);
  const players: FrameBlob[] = [];
  let nextLabel = 1;
  const maxArea = n * 0.03;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const s = y * w + x;
      if (!fg[s] || label[s]) continue;
      const lab = nextLabel++;
      let head = 0;
      let tail = 0;
      q[tail++] = s;
      label[s] = lab;
      let minX = x;
      let maxX = x;
      let minY = y;
      let maxY = y;
      while (head < tail) {
        const id = q[head++];
        const cx = id % w;
        const cy = (id / w) | 0;
        if (cx < minX) minX = cx;
        if (cx > maxX) maxX = cx;
        if (cy < minY) minY = cy;
        if (cy > maxY) maxY = cy;
        if (cx > 0 && fg[id - 1] && !label[id - 1]) { label[id - 1] = lab; q[tail++] = id - 1; }
        if (cx + 1 < w && fg[id + 1] && !label[id + 1]) { label[id + 1] = lab; q[tail++] = id + 1; }
        if (cy > 0 && fg[id - w] && !label[id - w]) { label[id - w] = lab; q[tail++] = id - w; }
        if (cy + 1 < h && fg[id + w] && !label[id + w]) { label[id + w] = lab; q[tail++] = id + w; }
      }
      const area = tail;
      const bw = maxX - minX + 1;
      const bh = maxY - minY + 1;
      if (area < 8 || area > maxArea || bh < 5) continue;
      const aspect = bh / bw;
      if (aspect < 0.9 || aspect > 6) continue;
      if (area / (bw * bh) < 0.2) continue;
      // touching the bottom edge = body cut off, foot unknown
      if (maxY >= h - 1) continue;
      // Upper-body colour: rows 15%..50% of the blob, foreground pixels of this blob only
      let sr = 0;
      let sg = 0;
      let sb = 0;
      let cnt = 0;
      const y1 = minY + Math.floor(bh * 0.15);
      const y2 = minY + Math.max(1, Math.ceil(bh * 0.5));
      for (let yy = y1; yy < y2; yy++) {
        for (let xx = minX; xx <= maxX; xx++) {
          const id = yy * w + xx;
          if (label[id] !== lab) continue;
          const p = id * 4;
          sr += data[p];
          sg += data[p + 1];
          sb += data[p + 2];
          cnt++;
        }
      }
      if (!cnt) continue;
      // Was the top of the body cut by the pitch edge (far side near the ad boards)?
      const cutTop = minY <= top[Math.min(w - 1, Math.max(0, Math.round((minX + maxX) / 2)))] + 1;
      players.push({
        footU: ((minX + maxX + 1) / 2) * scale,
        footV: (maxY + 1) * scale,
        heightPx: cutTop ? 0 : bh * scale,
        rgb: [sr / cnt, sg / cnt, sb / cnt],
      });
    }
  }

  // 4. Camera shift vs previous sample on a coarse gradient image of the pitch
  const gw = 160;
  const gh = Math.max(1, Math.round((h / w) * gw));
  const fx = w / gw;
  const gray = new Float32Array(gw * gh);
  for (let y = 0; y < gh; y++) {
    for (let x = 0; x < gw; x++) {
      const sx = Math.min(w - 1, Math.floor(x * fx));
      const sy = Math.min(h - 1, Math.floor(y * fx));
      const i = sy * w + sx;
      if (fg[i] || sy < top[sx]) {
        gray[y * gw + x] = NaN;
        continue;
      }
      const p = i * 4;
      gray[y * gw + x] = data[p] * 0.3 + data[p + 1] * 0.59 + data[p + 2] * 0.11;
    }
  }
  // Coarse colour histogram (4x4x4) for shot-change detection, kept at the end of the gray buffer.
  const hist = new Float32Array(64);
  for (let i = 0; i < n; i += 7) {
    const p = i * 4;
    hist[((data[p] >> 6) << 4) | ((data[p + 1] >> 6) << 2) | (data[p + 2] >> 6)]++;
  }
  const hs = hist.reduce((a, b) => a + b, 0) || 1;
  for (let i = 0; i < 64; i++) hist[i] /= hs;
  const grayOut = new Float32Array(gray.length + 64);
  grayOut.set(gray);
  grayOut.set(hist, gray.length);
  let cut = false;
  if (prevGray && prevGray.length === grayOut.length) {
    let l1 = 0;
    for (let i = 0; i < 64; i++) l1 += Math.abs(prevGray[gray.length + i] - hist[i]);
    cut = l1 > 0.5;
  }
  // A close-up shows a few very tall people: not a wide shot.
  const tallShare = players.filter((p) => p.heightPx / scale > h * 0.3).length;
  const closeUp = players.length > 0 && tallShare >= Math.max(1, players.length * 0.5);

  let shift: FrameObservation['shift'] = null;
  if (!cut && prevGray && prevGray.length === grayOut.length) {
    shift = estimateShift(prevGray.subarray(0, gray.length), gray, gw, gh);
    if (shift) shift = { dx: shift.dx * fx * scale, dy: shift.dy * fx * scale, score: shift.score };
  }

  const unusable = grassRatio < 0.3 || closeUp;
  return {
    obs: {
      t,
      grassRatio,
      unusable,
      cut,
      touchline: unusable ? null : touchline,
      shift,
      players: unusable ? [] : players,
      balls: unusable ? [] : ballCand,
      linePts: unusable ? [] : linePts,
    },
    gray: grayOut,
  };
}

/** Integer-pixel block matching of two coarse images (NaN = ignore). Returns how far content moved. */
function estimateShift(a: Float32Array, b: Float32Array, w: number, h: number): { dx: number; dy: number; score: number } | null {
  // high-pass both (remove mean per row) so lighting does not dominate
  const hp = (img: Float32Array) => {
    const out = new Float32Array(img.length);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = y * w + x;
        const c = img[i];
        const l = img[y * w + Math.max(0, x - 2)];
        const r = img[y * w + Math.min(w - 1, x + 2)];
        const u = img[Math.max(0, y - 2) * w + x];
        const d = img[Math.min(h - 1, y + 2) * w + x];
        out[i] = Number.isNaN(c) || Number.isNaN(l) || Number.isNaN(r) || Number.isNaN(u) || Number.isNaN(d) ? NaN : 4 * c - l - r - u - d;
      }
    }
    return out;
  };
  const A = hp(a);
  const B = hp(b);
  const R = 24;
  const RY = 10;
  let best = { dx: 0, dy: 0, score: Infinity };
  let second = Infinity;
  for (let dy = -RY; dy <= RY; dy++) {
    for (let dx = -R; dx <= R; dx++) {
      let sum = 0;
      let cnt = 0;
      for (let y = Math.max(0, -dy); y < Math.min(h, h - dy); y += 1) {
        for (let x = Math.max(0, -dx); x < Math.min(w, w - dx); x += 1) {
          const va = A[y * w + x];
          const vb = B[(y + dy) * w + (x + dx)];
          if (Number.isNaN(va) || Number.isNaN(vb)) continue;
          sum += Math.abs(va - vb);
          cnt++;
        }
      }
      if (cnt < w * h * 0.15) continue;
      const sc = sum / cnt;
      if (sc < best.score) {
        second = best.score;
        best = { dx, dy, score: sc };
      } else if (sc < second) second = sc;
    }
  }
  if (!Number.isFinite(best.score)) return null;
  return best;
}

// ------------------------------------------------------------------------------------------------
// Clip level: camera poses, teams, tracks

interface PoseEstimate {
  pose: CameraPose;
  source: 'touchline' | 'motion' | 'none';
}

/** Effective body height seen by blob detection (head to feet, slightly under real height). */
const BODY_H = 1.65;
/** Mean metres from visible markings to the drawn pitch above which a touchline fit is not trusted. */
const LINE_COST_MAX = 1.4;

function median(arr: number[]): number {
  if (!arr.length) return NaN;
  const s = [...arr].sort((a, b) => a - b);
  return s[s.length >> 1];
}

/** Player-height residual (median log ratio observed / predicted) for a pose. */
function heightResidual(rig: CameraRig, pose: CameraPose, players: FrameBlob[]): { r: number; n: number; all: number[] } {
  const res: number[] = [];
  for (const p of players) {
    if (p.heightPx <= 0) continue;
    const g = pixelToGround(rig, pose, p.footU, p.footV);
    if (!g || g[1] < -3 || g[1] > PITCH_W + 3 || g[0] < -3 || g[0] > PITCH_L + 3) continue;
    const head = worldToPixel(rig, pose, g[0], g[1], BODY_H);
    if (!head) continue;
    const pred = p.footV - head[1];
    if (pred <= 1) continue;
    res.push(Math.log(p.heightPx / pred));
  }
  return { r: res.length ? median(res) : 0, n: res.length, all: res };
}

function smoothSeries(vals: Array<number | null>, win: number, useMedian: boolean): Array<number | null> {
  return vals.map((v, i) => {
    if (v === null) return null;
    const bucket: number[] = [];
    for (let j = Math.max(0, i - win); j <= Math.min(vals.length - 1, i + win); j++) {
      const x = vals[j];
      if (x !== null) bucket.push(x);
    }
    if (!bucket.length) return v;
    return useMedian ? median(bucket) : bucket.reduce((a, b) => a + b, 0) / bucket.length;
  });
}


const F_GRID_STEPS = 28;

/** Best zoom for one frame: the focal length where observed and predicted player heights agree. */
function solveFrameZoom(
  rig: CameraRig,
  o: FrameObservation,
  width: number,
  cx: number,
  cy: number,
  prev: { pan: number; tilt: number },
): { f: number; pan: number; tilt: number; spread: number } | null {
  if (!o.touchline) return null;
  const tall = o.players.filter((p) => p.heightPx > 0);
  if (tall.length < 3) return null;
  let prevR: number | null = null;
  let prevF = NaN;
  for (let k = 0; k <= F_GRID_STEPS; k++) {
    const f = width * 0.5 * Math.pow(1.12, k);
    const pt = solvePanTilt(rig, f, cx, cy, width, o.touchline, prev);
    if (!pt.ok) {
      prevR = null;
      continue;
    }
    const { r, n } = heightResidual(rig, { f, pan: pt.pan, tilt: pt.tilt, cx, cy }, tall);
    if (n < 3) continue;
    if (prevR !== null && prevR > 0 && r <= 0 && k > 1 && k < F_GRID_STEPS) {
      const w0 = prevR / (prevR - r);
      const fz = Math.exp(Math.log(prevF) + w0 * (Math.log(f) - Math.log(prevF)));
      const fin = solvePanTilt(rig, fz, cx, cy, width, o.touchline, pt);
      if (!fin.ok) return null;
      const hr = heightResidual(rig, { f: fz, pan: fin.pan, tilt: fin.tilt, cx, cy }, tall);
      const dev = hr.all.map((v) => Math.abs(v - hr.r));
      return { f: fz, pan: fin.pan, tilt: fin.tilt, spread: median(dev) };
    }
    prevR = r;
    prevF = f;
  }
  return null;
}

/**
 * Where does the camera stand? Try a grid of heights and distances and keep the one where player
 * heights agree best from the far side to the near side of the picture.
 */
export function estimateRig(obs: FrameObservation[], width: number, height: number): CameraRig {
  const cx = width / 2;
  const cy = height / 2;
  const candidates = obs.filter((o) => !o.unusable && o.touchline && o.players.filter((p) => p.heightPx > 0).length >= 5);
  if (candidates.length < 3) return DEFAULT_RIG;
  const pick = candidates.filter((_, i) => i % Math.max(1, Math.floor(candidates.length / 30)) === 0).slice(0, 30);
  let best = DEFAULT_RIG;
  let bestCost = Infinity;
  for (const camH of [10, 14, 18, 22, 27, 33, 40]) {
    for (const dist of [10, 16, 22, 30, 38, 48, 60]) {
      const rig: CameraRig = { camX: 52.5, dist, height: camH };
      const cost = rigCost(rig, pick, width, cx, cy);
      if (cost < bestCost) {
        bestCost = cost;
        best = rig;
      }
    }
  }
  // refine around the best cell
  const coarse = best;
  for (const dh of [-3, -1.5, 0, 1.5, 3]) {
    for (const dd of [-5, -2.5, 0, 2.5, 5]) {
      const rig: CameraRig = { camX: 52.5, dist: Math.max(5, coarse.dist + dd), height: Math.max(6, coarse.height + dh) };
      const cost = rigCost(rig, pick, width, cx, cy);
      if (cost < bestCost) {
        bestCost = cost;
        best = rig;
      }
    }
  }
  return best;
}

/** Distance (m) from a pitch point to the nearest standard marking. */
export function distanceToMarking(x: number, y: number): number {
  const seg = (x1: number, y1: number, x2: number, y2: number) => {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const L = dx * dx + dy * dy;
    const t = L ? Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / L)) : 0;
    return Math.hypot(x - (x1 + t * dx), y - (y1 + t * dy));
  };
  let d = Math.min(
    seg(0, 0, PITCH_L, 0),
    seg(0, PITCH_W, PITCH_L, PITCH_W),
    seg(0, 0, 0, PITCH_W),
    seg(PITCH_L, 0, PITCH_L, PITCH_W),
    seg(52.5, 0, 52.5, PITCH_W),
    Math.abs(Math.hypot(x - 52.5, y - 34) - 9.15),
  );
  for (const [gx, s] of [
    [0, 1],
    [PITCH_L, -1],
  ] as const) {
    d = Math.min(
      d,
      seg(gx + s * 16.5, 13.84, gx + s * 16.5, 54.16),
      seg(gx, 13.84, gx + s * 16.5, 13.84),
      seg(gx, 54.16, gx + s * 16.5, 54.16),
      seg(gx + s * 5.5, 24.84, gx + s * 5.5, 43.16),
      seg(gx, 24.84, gx + s * 5.5, 24.84),
      seg(gx, 43.16, gx + s * 5.5, 43.16),
    );
    // penalty arc (outside the box only)
    if ((s === 1 && x > 16.5) || (s === -1 && x < PITCH_L - 16.5)) d = Math.min(d, Math.abs(Math.hypot(x - (gx + s * 11), y - 34) - 9.15));
  }
  return d;
}

/** How well the projected pitch-marking pixels land on real markings (lower is better, metres). */
function lineFitCost(rig: CameraRig, pose: CameraPose, pts: Array<[number, number]>): number | null {
  if (pts.length < 20) return null;
  let sum = 0;
  let n = 0;
  for (const [u, v] of pts) {
    const g = pixelToGround(rig, pose, u, v);
    if (!g) continue;
    if (g[0] < -5 || g[0] > PITCH_L + 5 || g[1] < -5 || g[1] > PITCH_W + 5) {
      sum += 2;
    } else {
      sum += Math.min(2, distanceToMarking(g[0], g[1]));
    }
    n++;
  }
  return n ? sum / n : null;
}

function rigCost(rig: CameraRig, pick: FrameObservation[], width: number, cx: number, cy: number): number {
  let prev = { pan: 0, tilt: Math.atan2(rig.height, rig.dist + PITCH_W * 0.6) };
  let sum = 0;
  for (const o of pick) {
    const z = solveFrameZoom(rig, o, width, cx, cy, prev);
    if (!z) {
      sum += 2;
      continue;
    }
    prev = { pan: z.pan, tilt: z.tilt };
    const lc = lineFitCost(rig, { f: z.f, pan: z.pan, tilt: z.tilt, cx, cy }, o.linePts);
    // pitch markings decide; height agreement breaks ties when there are few markings
    sum += (lc ?? 1) + z.spread * 2;
  }
  return sum / Math.max(1, pick.length);
}

export function estimateCameraPoses(
  obs: FrameObservation[],
  width: number,
  height: number,
  rig: CameraRig = DEFAULT_RIG,
): PoseEstimate[] {
  const cx = width / 2;
  const cy = height / 2;
  const nF = obs.length;

  // Pass 1: zoom per frame from player heights, using the touchline for pan/tilt.
  const fRaw: Array<number | null> = new Array(nF).fill(null);
  let prev = { pan: 0, tilt: Math.atan2(rig.height, rig.dist + PITCH_W * 0.6) };
  for (let i = 0; i < nF; i++) {
    const o = obs[i];
    if (o.unusable) continue;
    const z = solveFrameZoom(rig, o, width, cx, cy, prev);
    if (!z || z.spread > 0.12) continue;
    fRaw[i] = z.f;
    prev = { pan: z.pan, tilt: z.tilt };
  }
  // fill zoom gaps with the nearest known value, then smooth (zoom changes slowly)
  const known = fRaw.filter((v): v is number => v !== null);
  const fClip = known.length ? median(known) : width * 1.6;
  // zoom rarely changes by more than ~1.6x inside one clip: drop outliers against the clip median
  for (let i = 0; i < nF; i++) {
    const v = fRaw[i];
    if (v !== null && (v > fClip * 1.6 || v < fClip / 1.6)) fRaw[i] = null;
  }
  const fFilled: Array<number | null> = fRaw.map((v) => v);
  for (let i = 0; i < nF; i++) {
    if (fFilled[i] !== null) continue;
    let best: number | null = null;
    let bd = Infinity;
    for (let j = 0; j < nF; j++) {
      if (fRaw[j] === null) continue;
      const d = Math.abs(j - i);
      if (d < bd) {
        bd = d;
        best = fRaw[j];
      }
    }
    fFilled[i] = best ?? fClip;
  }
  const fSmooth = smoothSeries(smoothSeries(fFilled, 7, true), 4, false) as number[];

  // Pass 2: pan/tilt per frame from the touchline with the smoothed zoom.
  const pan: Array<number | null> = new Array(nF).fill(null);
  const tilt: Array<number | null> = new Array(nF).fill(null);
  prev = { pan: 0, tilt: Math.atan2(rig.height, rig.dist + PITCH_W * 0.6) };
  for (let i = 0; i < nF; i++) {
    const o = obs[i];
    if (o.unusable || !o.touchline) continue;
    const pt = solvePanTilt(rig, fSmooth[i], cx, cy, width, o.touchline, prev);
    if (!pt.ok) continue;
    // Near a corner the goal line or an ad board can pass for the touchline. Such a solution throws
    // the visible markings off the pitch drawing, so leave the frame to camera motion instead.
    const lc = lineFitCost(rig, { f: fSmooth[i], pan: pt.pan, tilt: pt.tilt, cx, cy }, o.linePts);
    if (lc !== null && lc > LINE_COST_MAX) continue;
    pan[i] = pt.pan;
    tilt[i] = pt.tilt;
    prev = { pan: pt.pan, tilt: pt.tilt };
  }

  // Pass 3: frames without a touchline follow the camera motion from the nearest solved frame,
  // with the drift spread out so both ends meet.
  const src: Array<PoseEstimate['source']> = pan.map((p) => (p === null ? 'none' : 'touchline'));
  const motionStep = (i: number): { dPan: number; dTilt: number } | null => {
    const s = obs[i].shift;
    if (!s || obs[i].unusable || obs[i].cut) return null;
    // content moved right (dx > 0) => camera turned left
    return { dPan: -Math.atan2(s.dx, fSmooth[i]), dTilt: Math.atan2(s.dy, fSmooth[i]) };
  };
  // forward fill
  const fwdPan: Array<number | null> = [...pan];
  const fwdTilt: Array<number | null> = [...tilt];
  for (let i = 1; i < nF; i++) {
    if (fwdPan[i] !== null) continue;
    const m = motionStep(i);
    if (fwdPan[i - 1] === null || !m) continue;
    fwdPan[i] = (fwdPan[i - 1] as number) + m.dPan;
    fwdTilt[i] = (fwdTilt[i - 1] as number) + m.dTilt;
  }
  // backward fill
  const bwdPan: Array<number | null> = [...pan];
  const bwdTilt: Array<number | null> = [...tilt];
  for (let i = nF - 2; i >= 0; i--) {
    if (bwdPan[i] !== null) continue;
    const m = motionStep(i + 1);
    if (bwdPan[i + 1] === null || !m) continue;
    bwdPan[i] = (bwdPan[i + 1] as number) - m.dPan;
    bwdTilt[i] = (bwdTilt[i + 1] as number) - m.dTilt;
  }
  const solvedPan = [...pan];
  const solvedTilt = [...tilt];
  for (let i = 0; i < nF; i++) {
    if (pan[i] !== null) continue;
    const a = fwdPan[i];
    const b = bwdPan[i];
    if (a !== null && b !== null) {
      // weight by distance to each anchor
      let l = i;
      while (l >= 0 && solvedPan[l] === null) l--;
      let r = i;
      while (r < nF && solvedPan[r] === null) r++;
      const wr = (i - l) / Math.max(1, r - l);
      pan[i] = a * (1 - wr) + b * wr;
      // the vertical texture shift is too coarse to integrate; tilt barely moves, so interpolate it
      tilt[i] =
        l >= 0 && r < nF
          ? (solvedTilt[l] as number) * (1 - wr) + (solvedTilt[r] as number) * wr
          : (fwdTilt[i] as number) * (1 - wr) + (bwdTilt[i] as number) * wr;
      src[i] = 'motion';
    } else if (a !== null) {
      pan[i] = a;
      tilt[i] = fwdTilt[i];
      src[i] = 'motion';
    } else if (b !== null) {
      pan[i] = b;
      tilt[i] = bwdTilt[i];
      src[i] = 'motion';
    }
  }
  // Light smoothing (a real camera turns smoothly), never across unusable frames
  const panS = smoothSeries(pan, 2, false);
  const tiltS = smoothSeries(tilt, 2, false);

  // Nothing solved at all: assume a centred camera, so at least shapes are right
  const anySolved = panS.some((p) => p !== null);
  return obs.map((o, i) => {
    if (o.unusable) return { pose: { f: fSmooth[i], pan: 0, tilt: 0.3, cx, cy }, source: 'none' as const };
    if (!anySolved || panS[i] === null) {
      return {
        pose: { f: fSmooth[i], pan: 0, tilt: Math.atan2(rig.height, rig.dist + PITCH_W * 0.5), cx, cy },
        source: 'none' as const,
      };
    }
    return { pose: { f: fSmooth[i], pan: panS[i] as number, tilt: tiltS[i] as number, cx, cy }, source: src[i] };
  });
  void height;
}

type Rgb = [number, number, number];

function kmeans(samples: Rgb[], k: number): { centers: Rgb[]; sizes: number[] } {
  if (samples.length < k) return { centers: samples.slice(), sizes: samples.map(() => 1) };
  // k-means++ style farthest-point init
  const centers: Rgb[] = [samples[Math.floor(samples.length / 2)]];
  while (centers.length < k) {
    let far = samples[0];
    let fd = -1;
    for (const s of samples) {
      let d = Infinity;
      for (const c of centers) d = Math.min(d, (s[0] - c[0]) ** 2 + (s[1] - c[1]) ** 2 + (s[2] - c[2]) ** 2);
      if (d > fd) {
        fd = d;
        far = s;
      }
    }
    centers.push([...far] as Rgb);
  }
  const sizes = new Array(k).fill(0);
  for (let it = 0; it < 20; it++) {
    const sum = centers.map(() => [0, 0, 0]);
    sizes.fill(0);
    for (const s of samples) {
      let bi = 0;
      let bd = Infinity;
      centers.forEach((c, ci) => {
        const d = (s[0] - c[0]) ** 2 + (s[1] - c[1]) ** 2 + (s[2] - c[2]) ** 2;
        if (d < bd) {
          bd = d;
          bi = ci;
        }
      });
      sum[bi][0] += s[0];
      sum[bi][1] += s[1];
      sum[bi][2] += s[2];
      sizes[bi]++;
    }
    centers.forEach((c, ci) => {
      if (sizes[ci]) centers[ci] = [sum[ci][0] / sizes[ci], sum[ci][1] / sizes[ci], sum[ci][2] / sizes[ci]];
    });
  }
  return { centers, sizes };
}

/** Colour feature that cares about hue and brightness but less about sun/shadow. */
function colourFeature(rgb: Rgb): Rgb {
  const s = rgb[0] + rgb[1] + rgb[2] + 1;
  return [(rgb[0] / s) * 300, (rgb[1] / s) * 300, Math.sqrt(s) * 4];
}

/** Inverse of colourFeature, for showing a cluster centre as a shirt colour. */
function featureToHex(f: Rgb): string {
  const sum = (f[2] / 4) ** 2;
  const r = (f[0] / 300) * sum;
  const g = (f[1] / 300) * sum;
  const b = Math.max(0, sum - r - g - 1);
  const h = (v: number) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0');
  return `#${h(r)}${h(g)}${h(b)}`;
}

interface Det {
  x: number;
  y: number;
  u: number;
  v: number;
  cluster: number;
}

interface LiveTrack {
  id: number;
  x: number;
  y: number;
  vx: number;
  vy: number;
  lastT: number;
  rows: Array<{ t: number; x: number; y: number; u: number; v: number; cluster: number }>;
}

export interface ClipResult {
  tracks: TrackRow[];
  frames: FrameMetaRow[];
  /** Share of sampled frames that were usable wide shots. */
  usableRatio: number;
  /** Share of usable frames whose camera pose came straight from the touchline. */
  touchlineRatio: number;
  /** Estimated camera position. */
  rig: CameraRig;
  /** The two shirt colours (home = the team defending the left goal), for the "which is our team" question. */
  teamColors: { home: { hex: string; share: number }; away: { hex: string; share: number } };
}

export function buildClip(
  obs: FrameObservation[],
  width: number,
  height: number,
  rigIn?: CameraRig,
): ClipResult {
  const rig = rigIn ?? estimateRig(obs, width, height);
  const poses = estimateCameraPoses(obs, width, height, rig);

  // Project detections onto the pitch
  const perFrame: Det[][] = [];
  const feats: Rgb[] = [];
  const featIndex: Array<[number, number]> = [];
  obs.forEach((o, fi) => {
    const dets: Det[] = [];
    if (!o.unusable && poses[fi].source !== 'none') {
      for (const p of o.players) {
        const g = pixelToGround(rig, poses[fi].pose, p.footU, p.footV);
        if (!g) continue;
        if (g[0] < -2 || g[0] > PITCH_L + 2 || g[1] < -2 || g[1] > PITCH_W + 2) continue;
        dets.push({ x: Math.max(0, Math.min(PITCH_L, g[0])), y: Math.max(0, Math.min(PITCH_W, g[1])), u: p.footU, v: p.footV, cluster: -1 });
        feats.push(colourFeature(p.rgb));
        featIndex.push([fi, dets.length - 1]);
      }
    }
    perFrame.push(dets);
  });

  // Team colours: 4 clusters, the two biggest are the teams, the rest (referee, keepers) set aside
  const sample = feats.length > 4000 ? feats.filter((_, i) => i % Math.ceil(feats.length / 4000) === 0) : feats;
  const { centers, sizes } = kmeans(sample, Math.min(4, Math.max(1, sample.length)));
  const order = sizes.map((s, i) => [s, i]).sort((a, b) => b[0] - a[0]).map((x) => x[1]);
  const teamA = order[0];
  const teamB = order[1] ?? order[0];
  const total = sizes.reduce((a, b) => a + b, 0) || 1;
  const clusterRole = centers.map((_, ci) => {
    if (ci === teamA) return 0;
    if (ci === teamB) return 1;
    // a large third cluster is usually one kit split by light: fold it into the nearer team
    if (sizes[ci] / total > 0.18) {
      const da = centers[ci].reduce((a, v, j) => a + (v - centers[teamA][j]) ** 2, 0);
      const db = centers[ci].reduce((a, v, j) => a + (v - centers[teamB][j]) ** 2, 0);
      return da <= db ? 0 : 1;
    }
    return 2; // other: referee, goalkeeper, staff
  });
  featIndex.forEach(([fi, di], k) => {
    const f = feats[k];
    let bi = 0;
    let bd = Infinity;
    centers.forEach((c, ci) => {
      const d = (f[0] - c[0]) ** 2 + (f[1] - c[1]) ** 2 + (f[2] - c[2]) ** 2;
      if (d < bd) {
        bd = d;
        bi = ci;
      }
    });
    perFrame[fi][di].cluster = clusterRole[bi];
  });

  // Tracking: greedy matching on sorted distances with speed gating and a team penalty
  const live: LiveTrack[] = [];
  const done: LiveTrack[] = [];
  let nextId = 1;
  const MAX_SPEED = 9.5; // m/s
  const KEEP_LOST = 1.2; // s
  obs.forEach((o, fi) => {
    const t = o.t;
    // drop tracks lost for too long or on a scene change
    for (let i = live.length - 1; i >= 0; i--) {
      if (o.unusable || o.cut || t - live[i].lastT > KEEP_LOST) done.push(...live.splice(i, 1));
    }
    const dets = perFrame[fi];
    const pairs: Array<[number, number, number]> = [];
    live.forEach((tr, ti) => {
      const dt = t - tr.lastT;
      const px = tr.x + tr.vx * dt * 0.5;
      const py = tr.y + tr.vy * dt * 0.5;
      const gate = 1.8 + MAX_SPEED * dt;
      dets.forEach((d, di) => {
        let dist = Math.hypot(d.x - px, d.y - py);
        const lastCluster = tr.rows[tr.rows.length - 1].cluster;
        if (lastCluster !== d.cluster) dist += 2.5;
        if (dist <= gate) pairs.push([dist, ti, di]);
      });
    });
    pairs.sort((a, b) => a[0] - b[0]);
    const usedT = new Set<number>();
    const usedD = new Set<number>();
    for (const [, ti, di] of pairs) {
      if (usedT.has(ti) || usedD.has(di)) continue;
      usedT.add(ti);
      usedD.add(di);
      const tr = live[ti];
      const d = dets[di];
      const dt = Math.max(1e-3, t - tr.lastT);
      tr.vx = 0.6 * tr.vx + 0.4 * ((d.x - tr.x) / dt);
      tr.vy = 0.6 * tr.vy + 0.4 * ((d.y - tr.y) / dt);
      tr.x = d.x;
      tr.y = d.y;
      tr.lastT = t;
      tr.rows.push({ t, x: d.x, y: d.y, u: d.u, v: d.v, cluster: d.cluster });
    }
    dets.forEach((d, di) => {
      if (usedD.has(di)) return;
      live.push({ id: nextId++, x: d.x, y: d.y, vx: 0, vy: 0, lastT: t, rows: [{ t, x: d.x, y: d.y, u: d.u, v: d.v, cluster: d.cluster }] });
    });
  });
  done.push(...live);

  // Which colour cluster defends the left goal? That team is "home" (attacks left -> right).
  let sumX0 = 0;
  let n0 = 0;
  let sumX1 = 0;
  let n1 = 0;
  for (const tr of done) {
    for (const r of tr.rows) {
      if (r.cluster === 0) {
        sumX0 += r.x;
        n0++;
      } else if (r.cluster === 1) {
        sumX1 += r.x;
        n1++;
      }
    }
  }
  const homeCluster = n0 && n1 && sumX1 / n1 < sumX0 / n0 ? 1 : 0;
  const clusterIdx = [teamA, teamB];
  const teamColors = {
    home: { hex: featureToHex(centers[clusterIdx[homeCluster]]), share: sizes[clusterIdx[homeCluster]] / total },
    away: { hex: featureToHex(centers[clusterIdx[1 - homeCluster]]), share: sizes[clusterIdx[1 - homeCluster]] / total },
  };

  const sampleDt = obs.length > 1 ? (obs[obs.length - 1].t - obs[0].t) / (obs.length - 1) : 0.2;
  const minRows = Math.max(3, Math.round(1.0 / Math.max(0.05, sampleDt)));
  const tracks: TrackRow[] = [];
  for (const tr of done) {
    if (tr.rows.length < minRows) continue;
    // majority team for the whole track
    const votes = [0, 0, 0];
    for (const r of tr.rows) votes[r.cluster < 0 ? 2 : r.cluster]++;
    const maj = votes.indexOf(Math.max(...votes));
    const team: TrackRow['team'] = maj === 2 ? 'none' : maj === homeCluster ? 'home' : 'away';
    const cls: TrackRow['cls'] = maj === 2 ? 'referee' : 'player';

    // fill short gaps (<= 1 s) by linear interpolation, then smooth with a 5-sample window
    const filled: Array<{ t: number; x: number; y: number; u: number; v: number; interp: boolean }> = [];
    for (let i = 0; i < tr.rows.length; i++) {
      const r = tr.rows[i];
      if (i > 0) {
        const p = tr.rows[i - 1];
        const gap = r.t - p.t;
        if (gap > sampleDt * 1.5 && gap <= 1.0 + 1e-6) {
          const steps = Math.round(gap / sampleDt);
          for (let s = 1; s < steps; s++) {
            const a = s / steps;
            filled.push({
              t: Number((p.t + gap * a).toFixed(3)),
              x: p.x + (r.x - p.x) * a,
              y: p.y + (r.y - p.y) * a,
              u: p.u + (r.u - p.u) * a,
              v: p.v + (r.v - p.v) * a,
              interp: true,
            });
          }
        }
      }
      filled.push({ t: r.t, x: r.x, y: r.y, u: r.u, v: r.v, interp: false });
    }
    for (let i = 0; i < filled.length; i++) {
      let sx = 0;
      let sy = 0;
      let c = 0;
      for (let j = Math.max(0, i - 2); j <= Math.min(filled.length - 1, i + 2); j++) {
        if (Math.abs(filled[j].t - filled[i].t) > sampleDt * 2.5 + 1e-6) continue;
        sx += filled[j].x;
        sy += filled[j].y;
        c++;
      }
      const r = filled[i];
      tracks.push({
        t: r.t,
        period: 1,
        track_id: tr.id,
        role_slot: -1,
        jersey_num: -1,
        cls,
        team,
        x: sx / c,
        y: sy / c,
        px_x: r.u,
        px_y: r.v,
        conf: r.interp ? 0.5 : 0.75,
        interpolated: r.interp,
        airborne_suspected: false,
      });
    }
  }

  // Ball: continuity-gated choice among candidates, short gaps filled
  let lastBall: { t: number; x: number; y: number } | null = null;
  const ballRows: TrackRow[] = [];
  obs.forEach((o, fi) => {
    if (o.unusable || poses[fi].source === 'none') {
      lastBall = null;
      return;
    }
    let best: { x: number; y: number; u: number; v: number } | null = null;
    let bd = Infinity;
    for (const b of o.balls) {
      const g = pixelToGround(rig, poses[fi].pose, b.u, b.v);
      if (!g || g[0] < -1 || g[0] > PITCH_L + 1 || g[1] < -1 || g[1] > PITCH_W + 1) continue;
      const lb = lastBall as { t: number; x: number; y: number } | null;
      const d = lb ? Math.hypot(g[0] - lb.x, g[1] - lb.y) : 0;
      const gate = lb ? 3 + 32 * (o.t - lb.t) : Infinity;
      if (d <= gate && d < bd) {
        bd = d;
        best = { x: g[0], y: g[1], u: b.u, v: b.v };
      }
    }
    if (best) {
      lastBall = { t: o.t, x: best.x, y: best.y };
      ballRows.push({
        t: o.t,
        period: 1,
        track_id: -1,
        role_slot: -1,
        jersey_num: -1,
        cls: 'ball',
        team: 'none',
        x: Math.max(0, Math.min(PITCH_L, best.x)),
        y: Math.max(0, Math.min(PITCH_W, best.y)),
        px_x: best.u,
        px_y: best.v,
        conf: 0.6,
        interpolated: false,
        airborne_suspected: false,
      });
    } else if (lastBall && o.t - (lastBall as { t: number }).t > 1.0) {
      lastBall = null;
    }
  });
  tracks.push(...ballRows);
  tracks.sort((a, b) => a.t - b.t || a.track_id - b.track_id);

  // Frame metadata (H = full-res pixel -> pitch metres)
  const frames: FrameMetaRow[] = obs.map((o, fi) => {
    const pe = poses[fi];
    const H = homographyFromPose(rig, pe.pose, width, height) ?? [1, 0, 0, 0, 1, 0, 0, 0, 1];
    const rows = tracks.filter((r) => r.t === o.t);
    return {
      t: o.t,
      scene_cut: o.unusable || o.cut,
      homography_quality: o.unusable || pe.source === 'none' ? 0.2 : pe.source === 'touchline' ? 0.85 : 0.65,
      H,
      visible_home: rows.filter((r) => r.team === 'home' && r.cls === 'player').length,
      visible_away: rows.filter((r) => r.team === 'away' && r.cls === 'player').length,
      cam: pe.source === 'none' ? undefined : { ...pe.pose, ...rig },
    };
  });

  const usable = obs.filter((o) => !o.unusable).length;
  const fromLine = poses.filter((p, i) => !obs[i].unusable && p.source === 'touchline').length;
  return {
    tracks,
    frames,
    usableRatio: obs.length ? usable / obs.length : 0,
    touchlineRatio: usable ? fromLine / usable : 0,
    rig,
    teamColors,
  };
}
