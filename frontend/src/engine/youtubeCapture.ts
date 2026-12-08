/**
 * YouTube link analysis with no server.
 *
 * A static site cannot download a YouTube video (CORS, signed stream URLs), but it can embed the
 * official player and, with the user's one-click permission, capture its own tab. The capture is
 * cropped to the player (Region Capture where available), each sampled frame goes through the same
 * `analyseFrame` as an uploaded file, and the segment is recorded so it can be replayed under the
 * overlay. Times come from the player's own clock, so ads, buffering or 2x playback do not shift them.
 */
import { finishBrowserAnalysis, type BrowserVisionProgress } from './browserVision';
import { analyseFrame, type FrameObservation } from './visionCore';

/** The few player calls the capture needs (the YouTube IFrame player, or a <video> in tests). */
export interface PlayerLike {
  getCurrentTime(): number;
  /** YouTube states: -1 unstarted, 0 ended, 1 playing, 2 paused, 3 buffering, 5 cued */
  getPlayerState(): number;
  seekTo(sec: number, allowSeekAhead: boolean): void;
  playVideo(): void;
  pauseVideo(): void;
  setPlaybackRate(rate: number): void;
  mute?(): void;
}

export function parseYouTubeId(url: string): string | null {
  const s = url.trim();
  if (/^[\w-]{11}$/.test(s)) return s;
  try {
    const u = new URL(s);
    const host = u.hostname.replace(/^www\.|^m\./, '');
    if (host === 'youtu.be') return u.pathname.slice(1, 12) || null;
    if (host.endsWith('youtube.com') || host.endsWith('youtube-nocookie.com')) {
      const v = u.searchParams.get('v');
      if (v) return v.slice(0, 11);
      const m = u.pathname.match(/\/(?:embed|shorts|live|v)\/([\w-]{11})/);
      if (m) return m[1];
    }
  } catch {
    // not a URL
  }
  return null;
}

/** Start time written in the link (t=90, t=1m30s), if any. */
export function parseStartFromUrl(url: string): number | null {
  try {
    const t = new URL(url.trim()).searchParams.get('t') ?? new URL(url.trim()).searchParams.get('start');
    if (!t) return null;
    if (/^\d+$/.test(t)) return Number(t);
    const m = t.match(/(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?/);
    if (!m) return null;
    return Number(m[1] ?? 0) * 3600 + Number(m[2] ?? 0) * 60 + Number(m[3] ?? 0);
  } catch {
    return null;
  }
}

let apiPromise: Promise<any> | null = null;

export function loadYouTubeApi(): Promise<any> {
  const w = window as any;
  if (w.YT?.Player) return Promise.resolve(w.YT);
  if (apiPromise) return apiPromise;
  apiPromise = new Promise((resolve, reject) => {
    const prev = w.onYouTubeIframeAPIReady;
    w.onYouTubeIframeAPIReady = () => {
      prev?.();
      resolve(w.YT);
    };
    const tag = document.createElement('script');
    tag.src = 'https://www.youtube.com/iframe_api';
    tag.async = true;
    tag.onerror = () => {
      apiPromise = null;
      reject(new Error('유튜브 플레이어를 불러오지 못했어요. 인터넷 연결을 확인해 주세요.'));
    };
    document.head.appendChild(tag);
  });
  return apiPromise;
}

export function captureSupported(): boolean {
  return typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getDisplayMedia && typeof MediaRecorder !== 'undefined';
}

export interface CaptureSession {
  stream: MediaStream;
  video: HTMLVideoElement;
  /** crop in captured-frame pixels; null when the track itself is already cropped to the player */
  crop: { x: number; y: number; w: number; h: number } | null;
  stop(): void;
}

/**
 * Ask to capture this tab and crop it to `target` (the player). Must run inside a click handler.
 */
export async function startTabCapture(target: HTMLElement): Promise<CaptureSession> {
  const stream: MediaStream = await (navigator.mediaDevices as any).getDisplayMedia({
    video: { frameRate: 30, displaySurface: 'browser' },
    audio: false,
    preferCurrentTab: true,
    selfBrowserSurface: 'include',
    surfaceSwitching: 'exclude',
  });
  const track = stream.getVideoTracks()[0];
  let cropped = false;
  const CropTarget = (window as any).CropTarget;
  if (CropTarget?.fromElement && typeof (track as any).cropTo === 'function') {
    try {
      const ct = await CropTarget.fromElement(target);
      await (track as any).cropTo(ct);
      cropped = true;
    } catch {
      cropped = false;
    }
  }
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;
  await video.play();
  await new Promise<void>((r) => {
    if (video.videoWidth) r();
    else video.onloadedmetadata = () => r();
  });

  let crop: CaptureSession['crop'] = null;
  if (!cropped) {
    // Without Region Capture: map the player's box in CSS pixels onto the captured frame
    const rect = target.getBoundingClientRect();
    const sx = video.videoWidth / window.innerWidth;
    const sy = video.videoHeight / window.innerHeight;
    crop = { x: rect.left * sx, y: rect.top * sy, w: rect.width * sx, h: rect.height * sy };
  }
  return {
    stream,
    video,
    crop,
    stop: () => {
      stream.getTracks().forEach((t) => t.stop());
      video.srcObject = null;
    },
  };
}

export interface CaptureRunOptions {
  player: PlayerLike;
  session: CaptureSession;
  startSec: number;
  endSec: number;
  rate: number;
  url: string;
  sampleFps?: number;
  onProgress?: (p: BrowserVisionProgress) => void;
  signal?: AbortSignal;
}

export interface CaptureResult {
  videoUrl: string;
  /** recorded seconds per match second (the recording runs at the playback rate) */
  videoTimeScale: number;
  projectState: any;
  metrics: any;
  tracks: any[];
  frames: any[];
  summary: { usableRatio: number; touchlineRatio: number; rig: any };
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function runCaptureAnalysis(o: CaptureRunOptions): Promise<CaptureResult> {
  const { player, session, rate } = o;
  const sampleFps = o.sampleFps ?? 5;
  const startSec = Math.max(0, o.startSec);
  const endSec = Math.max(startSec + 1, o.endSec);
  const span = endSec - startSec;

  // Output canvas at the player's real resolution: recorded, and the source of analysed frames
  const cap = session.video;
  const srcW = session.crop ? session.crop.w : cap.videoWidth;
  const srcH = session.crop ? session.crop.h : cap.videoHeight;
  // source rectangle inside the captured frame (player box, then minus letterbox bars)
  let src = session.crop ? { ...session.crop } : { x: 0, y: 0, w: srcW, h: srcH };
  const out = document.createElement('canvas');
  const octx = out.getContext('2d', { willReadFrequently: true })!;
  const small = document.createElement('canvas');
  const sctx = small.getContext('2d', { willReadFrequently: true })!;
  let outW = 0;
  let outH = 0;
  let aw = 0;
  let ah = 0;
  const size = () => {
    outW = Math.max(320, Math.round(Math.min(1280, src.w) / 2) * 2);
    outH = Math.max(180, Math.round(((src.h / src.w) * outW) / 2) * 2);
    out.width = outW;
    out.height = outH;
    aw = Math.min(640, outW);
    ah = Math.max(90, Math.round((outH / outW) * aw));
    small.width = aw;
    small.height = ah;
  };
  size();

  const draw = () => {
    octx.drawImage(cap, src.x, src.y, src.w, src.h, 0, 0, outW, outH);
  };

  /** The player letterboxes videos that are not 16:9; black bars confuse the pitch-line search. */
  const trimBars = () => {
    const d = octx.getImageData(0, 0, outW, outH).data;
    const lum = (x: number, y: number) => {
      const i = (y * outW + x) * 4;
      return 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
    };
    const rowDark = (y: number) => {
      let n = 0;
      for (let x = 0; x < outW; x += 4) if (lum(x, y) > 24) n += 1;
      return n < (outW / 4) * 0.02;
    };
    const colDark = (x: number) => {
      let n = 0;
      for (let y = 0; y < outH; y += 4) if (lum(x, y) > 24) n += 1;
      return n < (outH / 4) * 0.02;
    };
    let top = 0;
    while (top < outH * 0.3 && rowDark(top)) top += 1;
    let bot = outH - 1;
    while (bot > outH * 0.7 && rowDark(bot)) bot -= 1;
    let left = 0;
    while (left < outW * 0.3 && colDark(left)) left += 1;
    let right = outW - 1;
    while (right > outW * 0.7 && colDark(right)) right -= 1;
    if (top + (outH - 1 - bot) + left + (outW - 1 - right) < 6) return;
    const kx = src.w / outW;
    const ky = src.h / outH;
    src = { x: src.x + left * kx, y: src.y + top * ky, w: (right - left + 1) * kx, h: (bot - top + 1) * ky };
    size();
  };

  // Recorder on the cropped canvas
  const mime = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'].find((m) => MediaRecorder.isTypeSupported(m)) ?? '';
  const recStream = (out as any).captureStream(30) as MediaStream;
  const recorder = new MediaRecorder(recStream, mime ? { mimeType: mime, videoBitsPerSecond: 4_000_000 } : undefined);
  const chunks: Blob[] = [];
  recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);

  // Roll in 2 s early so the player's title bar has faded when the segment starts
  player.mute?.();
  player.setPlaybackRate(rate);
  player.seekTo(Math.max(0, startSec - 2), true);
  player.playVideo();

  // Smooth player clock: the IFrame API reports time in coarse steps
  let lastYt = -1;
  let lastAt = performance.now();
  const clock = () => {
    const yt = player.getCurrentTime();
    const now = performance.now();
    if (yt !== lastYt) {
      lastYt = yt;
      lastAt = now;
      return yt;
    }
    return player.getPlayerState() === 1 ? yt + ((now - lastAt) / 1000) * rate : yt;
  };

  const observations: FrameObservation[] = [];
  let prevGray: Float32Array | null = null;
  const step = 1 / sampleFps;
  let nextSample = startSec;
  let recording = false;
  let stalledSince = 0;
  let playingSince = 0;
  let trimmed = false;
  let lastProgressT = -1;
  const t0 = performance.now();

  await new Promise<void>((resolve, reject) => {
    const tick = () => {
      if (o.signal?.aborted) {
        reject(new DOMException('cancelled', 'AbortError'));
        return;
      }
      const state = player.getPlayerState();
      const t = clock();
      draw();
      if (state === 1 && !playingSince) playingSince = performance.now();
      // look for letterbox bars once the picture is on screen, before recording starts
      if (!trimmed && !recording && playingSince && (performance.now() - playingSince > 400 || t >= startSec - 0.05)) {
        trimBars();
        draw();
        trimmed = true;
      }
      if (!recording && trimmed && state === 1 && t >= startSec - 0.05) {
        recorder.start(1000);
        recording = true;
      }
      if (recording) {
        // keep the recording in step with the match clock: pause it while the player buffers
        if (state === 3 && recorder.state === 'recording') recorder.pause();
        if (state === 1 && recorder.state === 'paused') recorder.resume();
      }
      if (state === 1 && t >= nextSample && t <= endSec) {
        sctx.drawImage(out, 0, 0, aw, ah);
        const img = sctx.getImageData(0, 0, aw, ah).data;
        const tt = Number((t - startSec).toFixed(3));
        const { obs, gray } = analyseFrame(img, aw, ah, outW / aw, tt, prevGray);
        prevGray = gray;
        observations.push(obs);
        while (nextSample <= t) nextSample += step;
      }
      if (t >= endSec || state === 0) {
        resolve();
        return;
      }
      // the video stopped moving for 20 s (ad that cannot be skipped, network): give up clearly
      if (state !== 1) {
        if (!stalledSince) stalledSince = performance.now();
        if (performance.now() - stalledSince > 20000 && performance.now() - t0 > 25000) {
          reject(new Error('유튜브 영상이 재생되지 않아요. 광고나 네트워크 상태를 확인하고 다시 시도해 주세요.'));
          return;
        }
      } else {
        stalledSince = 0;
      }
      if (t - lastProgressT >= 0.5) {
        lastProgressT = t;
        const done = Math.min(1, Math.max(0, (t - startSec) / span));
        o.onProgress?.({
          stage: 'detection',
          progress: 0.02 + 0.83 * done,
          message: `유튜브 구간 재생하며 분석 중 ${Math.round(done * span)}/${Math.round(span)}초`,
        });
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }).finally(() => {
    player.pauseVideo();
  });

  if (recording && recorder.state !== 'inactive') {
    await new Promise<void>((r) => {
      recorder.onstop = () => r();
      recorder.stop();
    });
  }
  session.stop();
  if (observations.length < 5) {
    throw new Error('분석할 장면을 충분히 얻지 못했어요. 이 탭을 화면에 띄운 채로 다시 시도해 주세요.');
  }
  await sleep(0);
  const blob = new Blob(chunks, { type: mime || 'video/webm' });
  const videoUrl = URL.createObjectURL(blob);
  const res = finishBrowserAnalysis(observations, outW, outH, {
    filename: `youtube-${parseYouTubeId(o.url) ?? 'clip'}.webm`,
    durationSec: span,
    analysedSec: span,
    sampleFps,
    youtube: { url: o.url, start_sec: startSec, end_sec: endSec },
    onProgress: o.onProgress,
  });
  return { videoUrl, videoTimeScale: 1 / rate, ...res };
}
