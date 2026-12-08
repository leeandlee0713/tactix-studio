import React, { useEffect } from 'react';
import { useProjectStore } from '../store/projectStore';

const RATES = [0.25, 0.5, 1.0, 1.5, 2.0];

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
  } = useProjectStore();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes((e.target as HTMLElement)?.tagName)) return;
      if (e.key === 'ArrowRight') {
        setPlaying(false);
        setCurrentTime(currentTime + 0.1);
      } else if (e.key === 'ArrowLeft') {
        setPlaying(false);
        setCurrentTime(currentTime - 0.1);
      } else if (e.key === ' ') {
        e.preventDefault();
        setPlaying(!playing);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [currentTime, playing, setCurrentTime, setPlaying]);

  return (
    <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-3 flex flex-wrap items-center gap-3 text-xs">
      <button
        type="button"
        onClick={() => setPlaying(!playing)}
        className="px-3 py-1.5 rounded-lg bg-[#22e1ff] text-[#062230] font-bold"
      >
        {playing ? '일시정지' : '재생'}
      </button>

      <button
        type="button"
        onClick={() => {
          setPlaying(false);
          setCurrentTime(currentTime - 0.1);
        }}
        className="px-2 py-1 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#c5cee0]"
        title="이전 프레임 (←)"
      >
        ◀ 0.1s
      </button>
      <button
        type="button"
        onClick={() => {
          setPlaying(false);
          setCurrentTime(currentTime + 0.1);
        }}
        className="px-2 py-1 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#c5cee0]"
        title="다음 프레임 (→)"
      >
        0.1s ▶
      </button>

      <div className="flex-1 min-w-[180px] flex items-center gap-2">
        <span className="font-mono text-[#62d6a8]">{currentTime.toFixed(1)}s</span>
        <input
          type="range"
          min={0}
          max={duration}
          step={0.1}
          value={currentTime}
          onChange={(e) => setCurrentTime(Number(e.target.value))}
          className="w-full accent-[#22e1ff]"
        />
        <span className="font-mono text-[#8f9bb3]">{duration.toFixed(1)}s</span>
      </div>

      <div className="flex items-center gap-1">
        {RATES.map((r) => (
          <button
            key={r}
            type="button"
            onClick={() => setPlaybackRate(r)}
            className={`px-2 py-1 rounded text-[11px] border ${
              playbackRate === r ? 'border-[#22e1ff] text-[#22e1ff]' : 'border-[#1b2740] text-[#8f9bb3]'
            }`}
          >
            {r}x
          </button>
        ))}
      </div>

      <button
        type="button"
        onClick={() =>
          setLoopRange(
            loopRange ? null : [Math.max(0, currentTime - 3), Math.min(duration, currentTime + 3)],
          )
        }
        className={`px-2.5 py-1 rounded-lg border ${
          loopRange ? 'border-[#62d6a8] text-[#62d6a8] bg-[#62d6a8]/10' : 'border-[#1b2740] text-[#8f9bb3]'
        }`}
      >
        {loopRange ? `구간반복 ${loopRange[0].toFixed(1)}-${loopRange[1].toFixed(1)}s` : '구간 반복'}
      </button>

      <button
        type="button"
        onClick={() => {
          setFreezeFrame(!freezeFrame);
          if (!freezeFrame) setPlaying(false);
        }}
        className={`px-2.5 py-1 rounded-lg border ${
          freezeFrame ? 'border-[#ff5d8f] text-[#ff5d8f] bg-[#ff5d8f]/10' : 'border-[#1b2740] text-[#8f9bb3]'
        }`}
      >
        프리즈 프레임
      </button>
    </div>
  );
};
