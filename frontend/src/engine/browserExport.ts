/**
 * Client-side browser video telestration exporter using HTML5 Canvas + MediaRecorder.
 * Requires zero backend server.
 */
import { tokens } from '../theme/tokens';
import { type FrameMetaRow, frameMetaAt, invert3x3, projectPoint } from './homography';

export async function exportTelestrationInBrowser(opts: {
  layers: any[];
  durationSec: number;
  videoUrl?: string | null;
  fps?: number;
  /** Per-frame camera mapping from the analysis; drawings then stick to the grass as the camera pans. */
  frames?: FrameMetaRow[];
  onProgress?: (pct: number) => void;
}): Promise<{ blob: Blob; filename: string; encoder: string }> {
  const w = 960;
  const h = 540;
  const fps = opts.fps ?? 20;
  const duration = Math.max(2, Math.min(opts.durationSec || 10, 30));

  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d')!;

  let videoEl: HTMLVideoElement | null = null;
  if (opts.videoUrl) {
    videoEl = document.createElement('video');
    videoEl.src = opts.videoUrl;
    videoEl.muted = true;
    await new Promise<void>((resolve) => {
      videoEl!.onloadedmetadata = () => resolve();
      videoEl!.onerror = () => {
        videoEl = null;
        resolve();
      };
    });
  }

  const mimeType = MediaRecorder.isTypeSupported('video/mp4')
    ? 'video/mp4'
    : MediaRecorder.isTypeSupported('video/webm;codecs=vp9')
    ? 'video/webm;codecs=vp9'
    : 'video/webm';

  const stream = canvas.captureStream(fps);
  const recorder = new MediaRecorder(stream, { mimeType });
  const chunks: BlobPart[] = [];
  recorder.ondataavailable = (ev) => {
    if (ev.data.size > 0) chunks.push(ev.data);
  };

  const donePromise = new Promise<Blob>((resolve) => {
    recorder.onstop = () => resolve(new Blob(chunks, { type: mimeType }));
  });

  recorder.start();

  const totalFrames = Math.round(duration * fps);
  const frameIntervalMs = 1000 / fps;

  for (let i = 0; i < totalFrames; i++) {
    const t = (i / totalFrames) * duration;
    if (videoEl) {
      videoEl.currentTime = t;
      await new Promise<void>((resolve) => {
        videoEl!.onseeked = () => resolve();
      });
      ctx.drawImage(videoEl, 0, 0, w, h);
    } else {
      ctx.fillStyle = tokens.board.pitch;
      ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = 'rgba(255,255,255,0.7)';
      ctx.lineWidth = 2;
      ctx.strokeRect(24, 24, w - 48, h - 48);
      ctx.beginPath();
      ctx.moveTo(w / 2, 24);
      ctx.lineTo(w / 2, h - 24);
      ctx.stroke();
    }

    // pitch metres -> canvas pixels at this moment
    const fm = videoEl && opts.frames?.length ? frameMetaAt(opts.frames, t) : undefined;
    const Hinv = fm && !fm.scene_cut && fm.homography_quality > 0.3 ? invert3x3(fm.H) : null;
    const sx = videoEl ? w / (videoEl.videoWidth || w) : 1;
    const sy = videoEl ? h / (videoEl.videoHeight || h) : 1;
    const toPx = (x: number, y: number): [number, number] => {
      if (Hinv) {
        const [u, v] = projectPoint(Hinv, x, y);
        return [u * sx, v * sy];
      }
      return [(x / 105) * w, (y / 68) * h];
    };

    for (const l of opts.layers ?? []) {
      if (t < l.t_start || t > l.t_end) continue;
      const col = l.style?.color ?? tokens.cyan;
      ctx.save();
      ctx.strokeStyle = col;
      ctx.fillStyle = col;
      ctx.lineWidth = l.style?.width ?? 3;
      if (l.type === 'ring' && l.anchor) {
        const [cx, cy] = toPx(l.anchor.x, l.anchor.y);
        ctx.beginPath();
        ctx.ellipse(cx, cy, 22, Hinv ? 10 : 22, 0, 0, Math.PI * 2);
        ctx.stroke();
      } else if (l.type === 'pitch_text' && l.anchor) {
        const [cx, cy] = toPx(l.anchor.x, l.anchor.y);
        ctx.font = `600 20px ${tokens.font}`;
        ctx.fillText(l.text ?? '', cx, cy);
      } else if (l.type === 'spotlight' && l.anchor) {
        const [cx, cy] = toPx(l.anchor.x, l.anchor.y);
        ctx.fillStyle = `rgba(0,0,0,${l.style?.opacity ?? 0.55})`;
        ctx.beginPath();
        ctx.rect(0, 0, ctx.canvas.width, ctx.canvas.height);
        ctx.ellipse(cx, cy, 60, Hinv ? 26 : 60, 0, 0, Math.PI * 2, true);
        ctx.fill();
      } else if ((l.type === 'arrow' || l.type === 'block_line' || l.type === 'polygon') && l.points?.length >= 2) {
        // players' positions when the shape was drawn (the live app makes them follow the players)
        const px = (l.points as any[]).map((p) => toPx(p.x, p.y));
        ctx.lineJoin = 'round';
        ctx.lineCap = 'round';
        ctx.beginPath();
        px.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        if (l.type === 'polygon') {
          ctx.closePath();
          ctx.globalAlpha = l.style?.opacity ?? 0.22;
          ctx.fill();
          ctx.globalAlpha = 1;
        }
        ctx.stroke();
        if (l.type === 'arrow') {
          const [xa, ya] = px[px.length - 2];
          const [xb, yb] = px[px.length - 1];
          const ang = Math.atan2(yb - ya, xb - xa);
          ctx.beginPath();
          ctx.moveTo(xb, yb);
          ctx.lineTo(xb - 14 * Math.cos(ang - 0.45), yb - 14 * Math.sin(ang - 0.45));
          ctx.lineTo(xb - 14 * Math.cos(ang + 0.45), yb - 14 * Math.sin(ang + 0.45));
          ctx.closePath();
          ctx.fill();
        }
      }
      ctx.restore();
    }

    opts.onProgress?.((i + 1) / totalFrames);
    await new Promise((r) => setTimeout(r, Math.min(25, frameIntervalMs)));
  }

  recorder.stop();
  const blob = await donePromise;
  const ext = mimeType.includes('mp4') ? 'mp4' : 'webm';
  return { blob, filename: `tactix_drawing.${ext}`, encoder: `browser-${mimeType}` };
}
