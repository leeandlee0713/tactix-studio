/**
 * 100% client-side browser CV pipeline for local MP4/MOV/WebM files.
 * Decodes frames via <video> + offscreen <canvas>, detects turf/scene cuts,
 * player blobs + white ball candidates, clusters jersey colors (k=2), tracks IDs,
 * and computes full tactical metrics without any server.
 */
import type { TrackRow } from '../store/projectStore';
import { computeTacticalMetrics } from './analytics';
import { computeHomography, type FrameMetaRow, projectPoint } from './homography';

export interface BrowserVisionProgress {
  stage: string;
  progress: number;
  message: string;
}

function rgbToHsv(r: number, g: number, b: number): [number, number, number] {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const d = max - min;
  let h = 0;
  if (d > 1e-6) {
    if (max === rn) h = ((gn - bn) / d) % 6;
    else if (max === gn) h = (bn - rn) / d + 2;
    else h = (rn - gn) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  const s = max === 0 ? 0 : d / max;
  return [h, s, max];
}

function isGrass(r: number, g: number, b: number): boolean {
  const [h, s, v] = rgbToHsv(r, g, b);
  return h >= 55 && h <= 165 && s >= 0.14 && v >= 0.14;
}

function detectBlobs(
  data: Uint8ClampedArray,
  w: number,
  h: number,
): {
  grassRatio: number;
  players: Array<{ x1: number; y1: number; x2: number; y2: number; rgb: [number, number, number] }>;
  balls: Array<{ cx: number; cy: number }>;
} {
  const fg = new Uint8Array(w * h);
  let grassCnt = 0;
  for (let i = 0; i < w * h; i++) {
    const p = i * 4;
    if (isGrass(data[p], data[p + 1], data[p + 2])) {
      grassCnt++;
    } else {
      fg[i] = 1;
    }
  }
  const grassRatio = grassCnt / Math.max(1, w * h);

  // Connected component flood-fill (BFS)
  const visited = new Uint8Array(w * h);
  const q = new Int32Array(w * h);
  const players: Array<{ x1: number; y1: number; x2: number; y2: number; rgb: [number, number, number] }> = [];
  const balls: Array<{ cx: number; cy: number }> = [];

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const start = y * w + x;
      if (!fg[start] || visited[start]) continue;
      let head = 0;
      let tail = 0;
      q[tail++] = start;
      visited[start] = 1;
      let minX = x;
      let maxX = x;
      let minY = y;
      let maxY = y;
      let area = 0;
      let sumR = 0;
      let sumG = 0;
      let sumB = 0;
      let torsoCnt = 0;

      while (head < tail) {
        const idx = q[head++];
        const cx = idx % w;
        const cy = (idx / w) | 0;
        area++;
        if (cx < minX) minX = cx;
        if (cx > maxX) maxX = cx;
        if (cy < minY) minY = cy;
        if (cy > maxY) maxY = cy;

        const p = idx * 4;
        sumR += data[p];
        sumG += data[p + 1];
        sumB += data[p + 2];
        torsoCnt++;

        const nbs = [cx > 0 ? idx - 1 : -1, cx + 1 < w ? idx + 1 : -1, cy > 0 ? idx - w : -1, cy + 1 < h ? idx + w : -1];
        for (const nb of nbs) {
          if (nb >= 0 && fg[nb] && !visited[nb]) {
            visited[nb] = 1;
            q[tail++] = nb;
          }
        }
      }

      const bw = maxX - minX + 1;
      const bh = maxY - minY + 1;
      if (area < 4 || area > w * h * 0.12) continue;
      const aspect = bh / Math.max(1, bw);
      const meanR = sumR / Math.max(1, torsoCnt);
      const meanG = sumG / Math.max(1, torsoCnt);
      const meanB = sumB / Math.max(1, torsoCnt);

      if (bw <= 9 && bh <= 9 && aspect >= 0.5 && aspect <= 1.6 && (meanR + meanG + meanB) / 3 > 160) {
        balls.push({ cx: (minX + maxX) / 2, cy: (minY + maxY) / 2 });
      } else if (bh >= 8 && aspect >= 0.8 && aspect <= 4.5) {
        players.push({ x1: minX, y1: minY, x2: maxX, y2: maxY, rgb: [meanR, meanG, meanB] });
      }
    }
  }
  return { grassRatio, players, balls };
}

function kmeans2(samples: Array<[number, number, number]>): [[number, number, number], [number, number, number]] {
  if (samples.length < 2) {
    return [
      [34, 225, 255],
      [255, 93, 143],
    ];
  }
  let c0 = [...samples[0]] as [number, number, number];
  let c1 = [...samples[samples.length - 1]] as [number, number, number];
  // Pick farthest sample for c1
  let maxD = -1;
  for (const s of samples) {
    const d = (s[0] - c0[0]) ** 2 + (s[1] - c0[1]) ** 2 + (s[2] - c0[2]) ** 2;
    if (d > maxD) {
      maxD = d;
      c1 = [...s];
    }
  }
  for (let it = 0; it < 12; it++) {
    const s0 = [0, 0, 0];
    const s1 = [0, 0, 0];
    let n0 = 0;
    let n1 = 0;
    for (const s of samples) {
      const d0 = (s[0] - c0[0]) ** 2 + (s[1] - c0[1]) ** 2 + (s[2] - c0[2]) ** 2;
      const d1 = (s[0] - c1[0]) ** 2 + (s[1] - c1[1]) ** 2 + (s[2] - c1[2]) ** 2;
      if (d0 <= d1) {
        s0[0] += s[0];
        s0[1] += s[1];
        s0[2] += s[2];
        n0++;
      } else {
        s1[0] += s[0];
        s1[1] += s[1];
        s1[2] += s[2];
        n1++;
      }
    }
    if (n0 > 0) c0 = [s0[0] / n0, s0[1] / n0, s0[2] / n0];
    if (n1 > 0) c1 = [s1[0] / n1, s1[1] / n1, s1[2] / n1];
  }
  return [c0, c1];
}

export async function analyzeVideoInBrowser(
  file: File,
  onProgress?: (p: BrowserVisionProgress) => void,
  sampleFps = 4,
): Promise<{
  videoUrl: string;
  projectState: any;
  metrics: any;
  tracks: TrackRow[];
  frames: FrameMetaRow[];
}> {
  const videoUrl = URL.createObjectURL(file);
  const video = document.createElement('video');
  video.src = videoUrl;
  video.muted = true;
  video.playsInline = true;

  await new Promise<void>((resolve, reject) => {
    video.onloadedmetadata = () => resolve();
    video.onerror = () => reject(new Error('브라우저에서 이 영상 코덱을 열 수 없습니다 (MP4/H.264 또는 WebM 권장).'));
  });

  const duration = Math.max(1, video.duration || 10);
  const vw = video.videoWidth || 1280;
  const vh = video.videoHeight || 720;

  const aw = 320;
  const ah = Math.max(90, Math.round((vh / vw) * aw));
  const canvas = document.createElement('canvas');
  canvas.width = aw;
  canvas.height = ah;
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!;

  const defaultH = computeHomography(
    [
      [0, 0],
      [vw, 0],
      [vw, vh],
      [0, vh],
    ],
    [
      [0, 0],
      [105, 0],
      [105, 68],
      [0, 68],
    ],
  );

  const step = 1 / Math.max(1, sampleFps);
  const maxDuration = Math.min(duration, 300); // Browser MVP samples up to 5-min sequence smoothly
  const sampleTimes: number[] = [];
  for (let t = 0; t < maxDuration; t += step) {
    sampleTimes.push(Number(t.toFixed(3)));
  }

  const rawSamples: Array<{
    t: number;
    cut: boolean;
    players: Array<{ pxX: number; pxY: number; mx: number; my: number; rgb: [number, number, number] }>;
    ball: { pxX: number; pxY: number; mx: number; my: number } | null;
  }> = [];
  const rgbPool: Array<[number, number, number]> = [];

  for (let idx = 0; idx < sampleTimes.length; idx++) {
    const t = sampleTimes[idx];
    video.currentTime = t;
    await new Promise<void>((resolve) => {
      video.onseeked = () => resolve();
    });
    ctx.drawImage(video, 0, 0, aw, ah);
    const imgData = ctx.getImageData(0, 0, aw, ah).data;
    const { grassRatio, players, balls } = detectBlobs(imgData, aw, ah);
    const cut = grassRatio < 0.35;

    const scaleX = vw / aw;
    const scaleY = vh / ah;
    const pMapped = players.map((p) => {
      const pxX = ((p.x1 + p.x2) / 2) * scaleX;
      const pxY = p.y2 * scaleY;
      const [mx, my] = projectPoint(defaultH, pxX, pxY);
      if (rgbPool.length < 150) rgbPool.push(p.rgb);
      return {
        pxX,
        pxY,
        mx: Math.max(0, Math.min(105, mx)),
        my: Math.max(0, Math.min(68, my)),
        rgb: p.rgb,
      };
    });

    const ball = balls.length
      ? (() => {
          const pxX = balls[0].cx * scaleX;
          const pxY = balls[0].cy * scaleY;
          const [mx, my] = projectPoint(defaultH, pxX, pxY);
          return {
            pxX,
            pxY,
            mx: Math.max(0, Math.min(105, mx)),
            my: Math.max(0, Math.min(68, my)),
          };
        })()
      : null;

    rawSamples.push({ t, cut, players: pMapped, ball });
    if (onProgress && (idx % 3 === 0 || idx === sampleTimes.length - 1)) {
      onProgress({
        stage: 'detection',
        progress: 0.1 + 0.75 * ((idx + 1) / sampleTimes.length),
        message: `브라우저 프레임 분석 중 (${idx + 1}/${sampleTimes.length})`,
      });
    }
  }

  const [c0, c1] = kmeans2(rgbPool);

  // Simple nearest-neighbor track linking
  let nextTid = 1;
  let prevActive: Array<{ tid: number; mx: number; my: number; team: 'home' | 'away' }> = [];
  const tracks: TrackRow[] = [];
  const frames: FrameMetaRow[] = [];

  for (const fr of rawSamples) {
    if (fr.cut) prevActive = [];
    const curActive: typeof prevActive = [];
    const usedPrev = new Set<number>();
    let visH = 0;
    let visA = 0;

    for (const p of fr.players) {
      const d0 = (p.rgb[0] - c0[0]) ** 2 + (p.rgb[1] - c0[1]) ** 2 + (p.rgb[2] - c0[2]) ** 2;
      const d1 = (p.rgb[0] - c1[0]) ** 2 + (p.rgb[1] - c1[1]) ** 2 + (p.rgb[2] - c1[2]) ** 2;
      let team: 'home' | 'away' = d0 <= d1 ? 'home' : 'away';

      let bestTid = -1;
      let bestDist = 4.5; // max jump per step in meters
      for (let pi = 0; pi < prevActive.length; pi++) {
        if (usedPrev.has(pi)) continue;
        const pa = prevActive[pi];
        const dist = Math.hypot(p.mx - pa.mx, p.my - pa.my);
        if (dist < bestDist) {
          bestDist = dist;
          bestTid = pa.tid;
          team = pa.team;
          usedPrev.add(pi);
        }
      }
      if (bestTid < 0) bestTid = nextTid++;
      curActive.push({ tid: bestTid, mx: p.mx, my: p.my, team });
      if (team === 'home') visH++;
      else visA++;

      tracks.push({
        t: fr.t,
        period: 1,
        track_id: bestTid,
        role_slot: -1,
        jersey_num: -1,
        cls: 'player',
        team,
        x: p.mx,
        y: p.my,
        px_x: p.pxX,
        px_y: p.pxY,
        conf: 0.75,
        interpolated: false,
        airborne_suspected: false,
      });
    }
    prevActive = curActive;

    if (fr.ball) {
      tracks.push({
        t: fr.t,
        period: 1,
        track_id: -1,
        role_slot: -1,
        jersey_num: -1,
        cls: 'ball',
        team: 'none',
        x: fr.ball.mx,
        y: fr.ball.my,
        px_x: fr.ball.pxX,
        px_y: fr.ball.pxY,
        conf: 0.65,
        interpolated: false,
        airborne_suspected: false,
      });
    }

    frames.push({
      t: fr.t,
      scene_cut: fr.cut,
      homography_quality: fr.cut ? 0.3 : 0.85,
      H: defaultH,
      visible_home: visH,
      visible_away: visA,
    });
  }

  onProgress?.({ stage: 'analytics', progress: 0.9, message: '전술 지표 계산 중...' });

  const projectState = {
    schema_version: '2.0.0',
    project_id: `local-${Date.now()}`,
    source: {
      type: 'local',
      youtube: null,
      local: { filename: file.name, path_hint: file.name },
      dataset: null,
      fingerprint: {
        duration_sec: Number(duration.toFixed(3)),
        fps: sampleFps,
        width: vw,
        height: vh,
        sha256: null,
      },
    },
    pitch: { length_m: 105.0, width_m: 68.0 },
    periods: [{ period: 1, start_sec: 0.0, end_sec: Number(maxDuration.toFixed(3)), home_attack_direction: 'ltr' }],
    calibration: { keyframes: [] },
    teams: { home: { name: 'Home', color: '#22e1ff' }, away: { name: 'Away', color: '#ff5d8f' } },
    roster: [],
    id_merges: [],
    telestration_layers: [],
    ui: { board_overlays: ['avg_formation', 'line_gaps'], playback_rate: 1.0, label_mode: 'number' },
    artifacts: { tracks_dir: 'tracks/', metrics: 'tactical_metrics.json', job_id: null },
  };

  const { metrics, enrichedTracks } = computeTacticalMetrics(tracks, frames, projectState);
  onProgress?.({ stage: 'done', progress: 1.0, message: '브라우저 분석 완료' });

  return { videoUrl, projectState, metrics, tracks: enrichedTracks, frames };
}
