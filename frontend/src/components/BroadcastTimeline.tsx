import { FastForward } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { hms, parseHms, segmentAt } from '../engine/broadcastPlayback';
import { SHOT_LABEL_KO } from '../engine/broadcastTypes';
import { useProjectStore } from '../store/projectStore';

const HATCH = 'repeating-linear-gradient(135deg, #3a3a3e 0 3px, #26262a 3px 6px)';

/** Shot bar (tactical wide shots vs close-ups / replays), skip toggle, HH:MM:SS jump and quick jumps. */
export const BroadcastTimeline: React.FC = () => {
  const { broadcast, currentTime, duration, skipNonTactical, setBroadcastFlag, setCurrentTime, goLive } = useProjectStore();
  const [text, setText] = useState('');
  const [bad, setBad] = useState(false);
  const meta = broadcast?.meta;

  const bars = useMemo(() => {
    if (!meta) return [];
    return meta.segments
      .filter((s) => s.shot_type !== 'MAIN_WIDE')
      .map((s) => ({ ...s, left: (s.start / meta.duration_sec) * 100, width: Math.max(0.12, ((s.end - s.start) / meta.duration_sec) * 100) }));
  }, [meta]);

  if (!meta) return null;
  const seg = segmentAt(meta.segments, currentTime);
  const seek = (t: number) => {
    goLive();
    setCurrentTime(Math.max(0, Math.min(duration, t)));
  };
  const jumps = [
    ...meta.periods.map((p) => ({ t: p.start, label: p.period === 1 ? '전반' : '후반' })),
    ...(meta.events ?? []).filter((e) => e.kind !== 'period'),
  ];

  return (
    <section className="panel flex flex-col gap-3 px-4 py-3" aria-label="중계 구간" data-testid="broadcast-timeline">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-[13px] text-ink">
          {meta.title ?? '중계화면 분석'}
          <span className="ml-2 font-mono text-[12px] tabular-nums text-ink-2" data-testid="broadcast-clock">
            {hms(currentTime)} / {hms(meta.duration_sec)}
          </span>
        </span>
        <span className="text-[12px] text-muted tabular-nums">
          지금 화면: <span className="text-ink-2">{seg ? SHOT_LABEL_KO[seg.shot_type] : '–'}</span>
          {meta.summary?.main_wide_ratio != null && ` · 전술 화면 비율 ${Math.round(meta.summary.main_wide_ratio * 100)}%`}
        </span>
      </div>

      <div
        className="relative h-5 w-full cursor-pointer overflow-hidden rounded bg-[#1d3a2a]"
        role="slider"
        aria-label="경기 구간 막대"
        aria-valuemin={0}
        aria-valuemax={Math.round(meta.duration_sec)}
        aria-valuenow={Math.round(currentTime)}
        data-testid="segment-bar"
        title="초록: 전술 화면(분석에 사용) · 빗금: 클로즈업·리플레이 등 비전술 컷"
        onClick={(e) => {
          const r = (e.currentTarget as HTMLDivElement).getBoundingClientRect();
          seek(((e.clientX - r.left) / r.width) * meta.duration_sec);
        }}
      >
        {bars.map((b, i) => (
          <div
            key={i}
            className="absolute top-0 h-full"
            style={{ left: `${b.left}%`, width: `${b.width}%`, background: b.shot_type === 'REPLAY' || b.shot_type === 'CLOSEUP' ? HATCH : '#2a2a2e' }}
          />
        ))}
        {(meta.events ?? [])
          .filter((e) => e.kind !== 'period')
          .map((e, i) => (
            <div key={`e${i}`} className="absolute top-0 h-full w-px bg-white/60" style={{ left: `${(e.t / meta.duration_sec) * 100}%` }} title={`${hms(e.t)} ${e.label}`} />
          ))}
        <div className="absolute top-0 h-full w-0.5 bg-white" style={{ left: `${(currentTime / meta.duration_sec) * 100}%` }} />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="chip gap-1.5"
          aria-pressed={skipNonTactical}
          data-testid="toggle-skip"
          onClick={() => setBroadcastFlag('skipNonTactical', !skipNonTactical)}
          title="재생 중 클로즈업·리플레이·로우 앵글 컷을 건너뛰고 다음 전술 화면으로 이동"
        >
          <FastForward size={16} strokeWidth={1.5} />
          비전술 컷 자동 건너뛰기
        </button>
        <form
          className="flex items-center gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            const t = parseHms(text);
            setBad(t == null);
            if (t != null) seek(t);
          }}
        >
          <input
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setBad(false);
            }}
            placeholder="00:45:30"
            aria-label="이동할 시간 (시:분:초)"
            data-testid="time-input"
            className={`field h-8 w-28 font-mono text-[12px] tabular-nums ${bad ? 'border-red-400' : ''}`}
          />
          <button type="submit" className="btn-ghost btn-sm">
            이동
          </button>
        </form>
        <div className="flex flex-wrap items-center gap-1" aria-label="빠른 이동">
          {jumps.map((j, i) => (
            <button key={i} type="button" className="chip font-mono text-[12px] tabular-nums" onClick={() => seek(j.t)} title={`${hms(j.t)}로 이동`}>
              {j.label}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
};
