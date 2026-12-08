/**
 * Client-side browser video telestration exporter using HTML5 Canvas + MediaRecorder.
 * Requires zero backend server.
 */
import { tokens } from '../theme/tokens';

export async function exportTelestrationInBrowser(opts: {
  layers: any[];
  durationSec: number;
  videoUrl?: string | null;
  fps?: number;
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
      ctx.strokeStyle = tokens.mint;
      ctx.lineWidth = 2;
      ctx.strokeRect(24, 24, w - 48, h - 48);
      ctx.beginPath();
      ctx.moveTo(w / 2, 24);
      ctx.lineTo(w / 2, h - 24);
      ctx.stroke();
    }

    for (const l of opts.layers ?? []) {
      if (t < l.t_start || t > l.t_end) continue;
      const col = l.style?.color ?? tokens.cyan;
      ctx.save();
      ctx.strokeStyle = col;
      ctx.fillStyle = col;
      ctx.lineWidth = l.style?.width ?? 3;
      if (l.type === 'ring' && l.anchor) {
        const cx = (l.anchor.x / 105) * w;
        const cy = (l.anchor.y / 68) * h;
        ctx.beginPath();
        ctx.arc(cx, cy, 22, 0, Math.PI * 2);
        ctx.stroke();
      } else if (l.type === 'pitch_text' && l.anchor) {
        const cx = (l.anchor.x / 105) * w;
        const cy = (l.anchor.y / 68) * h;
        ctx.font = 'bold 20px sans-serif';
        ctx.fillText(l.text ?? '', cx, cy);
      } else if (l.type === 'arrow' && l.points?.length >= 2) {
        const x0 = (l.points[0].x / 105) * w;
        const y0 = (l.points[0].y / 68) * h;
        const x1 = (l.points[1].x / 105) * w;
        const y1 = (l.points[1].y / 68) * h;
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.stroke();
      }
      ctx.restore();
    }

    opts.onProgress?.((i + 1) / totalFrames);
    await new Promise((r) => setTimeout(r, Math.min(25, frameIntervalMs)));
  }

  recorder.stop();
  const blob = await donePromise;
  const ext = mimeType.includes('mp4') ? 'mp4' : 'webm';
  return { blob, filename: `tactix_telestration.${ext}`, encoder: `browser-${mimeType}` };
}
