import { X } from 'lucide-react';
import React, { useEffect, useRef, useState } from 'react';
import type { BrowserVisionProgress } from '../engine/browserVision';
import {
  captureSupported,
  loadYouTubeApi,
  parseYouTubeId,
  runCaptureAnalysis,
  startTabCapture,
  type CaptureResult,
  type PlayerLike,
} from '../engine/youtubeCapture';

interface Props {
  url: string;
  startSec: number;
  endSec: number;
  onClose: () => void;
  onDone: (res: CaptureResult) => void;
  onProgress: (p: BrowserVisionProgress | null) => void;
}

const YT_ERRORS: Record<number, string> = {
  2: '유튜브 링크 형식이 맞지 않아요.',
  5: '이 영상은 브라우저 플레이어로 재생할 수 없어요.',
  100: '영상을 찾을 수 없어요 (삭제되었거나 비공개).',
  101: '영상 주인이 다른 사이트에서 재생하는 것을 막아 두었어요. 영상 파일을 올려 주세요.',
  150: '영상 주인이 다른 사이트에서 재생하는 것을 막아 두었어요. 영상 파일을 올려 주세요.',
};

/** Test hook: E2E sets window.__TACTIX_YT_MOCK__ to a local video URL to stand in for YouTube. */
function mockVideoUrl(): string | null {
  return (window as any).__TACTIX_YT_MOCK__ ?? null;
}

function wrapVideo(v: HTMLVideoElement): PlayerLike {
  return {
    getCurrentTime: () => v.currentTime,
    getPlayerState: () => (v.ended ? 0 : v.paused ? 2 : v.readyState < 3 ? 3 : 1),
    seekTo: (s) => {
      v.currentTime = s;
    },
    playVideo: () => {
      v.play().catch(() => {});
    },
    pauseVideo: () => v.pause(),
    setPlaybackRate: (r) => {
      v.playbackRate = r;
    },
    mute: () => {
      v.muted = true;
    },
  };
}

export const YoutubeCaptureModal: React.FC<Props> = ({ url, startSec, endSec, onClose, onDone, onProgress }) => {
  const hostRef = useRef<HTMLDivElement>(null);
  const mockRef = useRef<HTMLVideoElement>(null);
  const playerRef = useRef<PlayerLike | null>(null);
  const targetRef = useRef<HTMLElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<BrowserVisionProgress | null>(null);
  const [rate, setRate] = useState(2);
  const mock = mockVideoUrl();
  const videoId = parseYouTubeId(url);
  const span = Math.max(1, endSec - startSec);

  useEffect(() => {
    if (mock) {
      const v = mockRef.current!;
      playerRef.current = wrapVideo(v);
      targetRef.current = v;
      const onMeta = () => setReady(true);
      if (v.readyState >= 1) setReady(true);
      else v.addEventListener('loadedmetadata', onMeta, { once: true });
      return;
    }
    if (!videoId) {
      setError('유튜브 링크에서 영상 주소를 찾지 못했어요.');
      return;
    }
    let player: any = null;
    let alive = true;
    loadYouTubeApi()
      .then((YT) => {
        if (!alive || !hostRef.current) return;
        const el = document.createElement('div');
        hostRef.current.innerHTML = '';
        hostRef.current.appendChild(el);
        player = new YT.Player(el, {
          videoId,
          width: '100%',
          height: '100%',
          playerVars: {
            controls: 0,
            disablekb: 1,
            fs: 0,
            iv_load_policy: 3,
            modestbranding: 1,
            playsinline: 1,
            rel: 0,
            start: Math.floor(startSec),
          },
          events: {
            onReady: () => {
              if (!alive) return;
              playerRef.current = player;
              targetRef.current = player.getIframe();
              setReady(true);
            },
            onError: (e: any) => alive && setError(YT_ERRORS[e?.data] ?? `유튜브 플레이어 오류 (${e?.data})`),
          },
        });
      })
      .catch((err) => alive && setError(err.message));
    return () => {
      alive = false;
      abortRef.current?.abort();
      try {
        player?.destroy?.();
      } catch {
        // ignore
      }
    };
  }, [videoId, startSec, mock]);

  const start = async () => {
    if (!playerRef.current || !targetRef.current) return;
    setError(null);
    let session;
    const asked = performance.now();
    try {
      session = await startTabCapture(targetRef.current);
    } catch (err: any) {
      // refused in well under a second: no picker was shown, the browser itself blocks capture
      // (in-app browsers, some managed PCs)
      const blocked = performance.now() - asked < 600;
      setError(
        err?.name === 'NotAllowedError' && !blocked
          ? '화면 공유를 허락해야 분석할 수 있어요. 다시 누르고 "이 탭"을 공유해 주세요.'
          : '이 브라우저는 화면 공유(탭 녹화)를 막아 두었어요. PC용 크롬이나 엣지에서 이 사이트를 열어 주세요.',
      );
      return;
    }
    setRunning(true);
    const ctl = new AbortController();
    abortRef.current = ctl;
    const report = (p: BrowserVisionProgress) => {
      setProgress(p);
      onProgress(p);
    };
    try {
      const res = await runCaptureAnalysis({
        player: playerRef.current,
        session,
        startSec,
        endSec,
        rate,
        url,
        onProgress: report,
        signal: ctl.signal,
      });
      onProgress(null);
      onDone(res);
    } catch (err: any) {
      session.stop();
      onProgress(null);
      setRunning(false);
      if (err?.name !== 'AbortError') setError(err?.message ?? String(err));
    }
  };

  const supported = captureSupported();
  const pct = Math.round((progress?.progress ?? 0) * 100);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4" role="dialog" aria-modal="true" aria-label="유튜브 구간 분석">
      <div className="flex w-full max-w-[1100px] flex-col gap-4 rounded-2xl border border-line bg-card p-5">
        <div className="flex items-center justify-between">
          <h2 className="panel-title">유튜브 구간 분석</h2>
          <button
            type="button"
            onClick={() => {
              abortRef.current?.abort();
              onClose();
            }}
            className="icon-btn"
            aria-label="닫기"
          >
            <X size={18} strokeWidth={1.5} />
          </button>
        </div>

        <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-black">
          {mock ? (
            <video ref={mockRef} src={mock} muted playsInline className="h-full w-full" data-testid="yt-mock" />
          ) : (
            <div ref={hostRef} className="h-full w-full" />
          )}
          {/* clicks on the player would pause it or open YouTube's own overlays, which then get analysed */}
          <div className="absolute inset-0" aria-hidden="true" data-testid="yt-shield" />
        </div>

        {running ? (
          <div className="flex flex-col gap-2" role="status">
            <div className="flex items-center justify-between text-[13px] text-ink-2">
              <span>{progress?.message ?? '재생 준비 중'}</span>
              <span className="tabular-nums text-ink">{pct}%</span>
            </div>
            <span className="h-1 w-full overflow-hidden rounded-full bg-raised">
              <span className="block h-1 rounded-full bg-accent transition-[width] duration-300 ease-out" style={{ width: `${pct}%` }} />
            </span>
            <p className="text-[12px] text-muted">이 탭을 화면에 띄워 둔 채로 기다려 주세요. 다른 탭으로 가면 녹화가 멈춰요.</p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-[640px] text-[13px] leading-relaxed text-ink-2">
              {startSec}초부터 {endSec}초까지 {span}초를 재생하면서 이 브라우저에서 바로 분석해요. 시작을 누르면 화면 공유 창이 뜨는데, <b className="font-medium text-ink">이 탭</b>을 골라 공유해 주세요. 영상은 서버로 가지 않아요.
            </p>
            <div className="flex items-center gap-2">
              <div className="seg" role="radiogroup" aria-label="재생 속도">
                {[1, 2].map((r) => (
                  <button key={r} type="button" aria-pressed={rate === r} onClick={() => setRate(r)} className="seg-btn">
                    {r}배속
                  </button>
                ))}
              </div>
              <button type="button" onClick={start} disabled={!ready || !supported} className="btn-primary" data-testid="yt-capture-start">
                분석 시작 (약 {Math.ceil(span / rate)}초)
              </button>
            </div>
          </div>
        )}
        {!supported && <p className="text-[13px] text-[#f0cf7a]">이 브라우저는 탭 녹화를 지원하지 않아요. PC용 크롬이나 엣지에서 열어 주세요.</p>}
        {error && <p className="text-[13px] text-[#ff8a8e]">{error}</p>}
      </div>
    </div>
  );
};
