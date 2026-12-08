import { ChevronLeft, ChevronRight, Pause, Play, Repeat, Snowflake } from 'lucide-react';
import React, { useEffect } from 'react';
import { useProjectStore } from '../store/projectStore';

const RATES = [0.25, 0.5, 1.0, 1.5, 2.0];

function clock(sec: number): string {
  const s = Math.max(0, sec);
  const m = Math.floor(s / 60);
  const r = s - m * 60;
  return `${m}:${r.toFixed(1).padStart(4, '0')}`;
}

export const TimelineEditor: React.FC = () => {
  const {
    currentTime,
    duration,
    playing,
    playbackRate,
    loopRange,
    freezeFrame,
    setCurrentTime,
    setPlaying,
    setPlaybackRate,
    setLoopRange,
    setFreezeFrame,
    goLive,
  } = useProjectStore();
  const play = (on: boolean) => {
    if (on) goLive(); // leaving the settled-formation view: the board follows the video
    setPlaying(on);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === 'ArrowRight') {
        setPlaying(false);
        setCurrentTime(currentTime + 0.1);
      } else if (e.key === 'ArrowLeft') {
        setPlaying(false);
        setCurrentTime(currentTime - 0.1);
      } else if (e.key === ' ') {
        e.preventDefault();
        play(!playing);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [currentTime, playing, setCurrentTime, setPlaying, goLive]);

  return (
    <section className="panel flex flex-wrap items-center gap-x-4 gap-y-3 px-4 py-3" aria-label="재생">
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => play(!playing)}
          className="btn-primary h-9 w-9 px-0"
          aria-label={playing ? '일시정지' : '재생'}
          title="재생 / 일시정지 (스페이스)"
        >
          {playing ? <Pause size={16} strokeWidth={1.5} /> : <Play size={16} strokeWidth={1.5} />}
        </button>
        <button
          type="button"
          onClick={() => {
            setPlaying(false);
            setCurrentTime(currentTime - 0.1);
          }}
          className="icon-btn"
          aria-label="0.1초 뒤로"
          title="0.1초 뒤로 (←)"
        >
          <ChevronLeft size={16} strokeWidth={1.5} />
        </button>
        <button
          type="button"
          onClick={() => {
            setPlaying(false);
            setCurrentTime(currentTime + 0.1);
          }}
          className="icon-btn"
          aria-label="0.1초 앞으로"
          title="0.1초 앞으로 (→)"
        >
          <ChevronRight size={16} strokeWidth={1.5} />
        </button>
      </div>

      <div className="flex min-w-[220px] flex-1 items-center gap-3">
        <span className="w-16 shrink-0 whitespace-nowrap text-right font-mono text-[12px] tabular-nums text-ink">{clock(currentTime)}</span>
        <input
          type="range"
          min={0}
          max={duration}
          step={0.1}
          value={currentTime}
          onChange={(e) => {
            goLive();
            setCurrentTime(Number(e.target.value));
          }}
          className="h-1 w-full cursor-pointer accent-[#ededed]"
          aria-label="재생 위치"
        />
        <span className="w-16 shrink-0 whitespace-nowrap font-mono text-[12px] tabular-nums text-muted">{clock(duration)}</span>
      </div>

      <div className="seg" role="group" aria-label="재생 속도">
        {RATES.map((r) => (
          <button key={r} type="button" aria-pressed={playbackRate === r} onClick={() => setPlaybackRate(r)} className="seg-btn tabular-nums">
            {r}×
          </button>
        ))}
      </div>

      <div className="flex items-center gap-1">
        <button
          type="button"
          aria-pressed={!!loopRange}
          onClick={() => setLoopRange(loopRange ? null : [Math.max(0, currentTime - 3), Math.min(duration, currentTime + 3)])}
          className="chip gap-1.5"
          title="지금 위치 앞뒤 3초를 반복 재생"
        >
          <Repeat size={16} strokeWidth={1.5} />
          {loopRange ? `${loopRange[0].toFixed(1)}–${loopRange[1].toFixed(1)}초 반복` : '구간 반복'}
        </button>
        <button
          type="button"
          aria-pressed={freezeFrame}
          onClick={() => {
            setFreezeFrame(!freezeFrame);
            if (!freezeFrame) setPlaying(false);
          }}
          className="chip gap-1.5"
          title="영상은 멈추고 전술판만 보기"
        >
          <Snowflake size={16} strokeWidth={1.5} />
          화면 멈춤
        </button>
      </div>
    </section>
  );
};
