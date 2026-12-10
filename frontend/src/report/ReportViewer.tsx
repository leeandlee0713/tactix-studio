import { AnalysisConsole } from './AnalysisConsole';
import { FileJson, Pause, Play, RotateCcw, Upload, X } from 'lucide-react';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PositionBadge } from '../components/PositionBadge';
import { tokens } from '../theme/tokens';
import { Layer1Dashboard } from './Layer1Dashboard';
import { ReportBoard, toBoard } from './ReportBoard';
import {
  CHANNEL_KO,
  PATTERN_KEYS,
  PATTERN_LABEL,
  SHAPE_HINT,
  SHAPE_LABEL,
  type Pattern,
  type PatternKey,
  type ShapeKey,
  type TactixReport,
} from './types';
import { frameAt, validateReport } from './validate';

const STORAGE_KEY = 'tactix_last_report';
const SAMPLE_URL = `${import.meta.env.BASE_URL}samples/sample_report.json`;
const SPEEDS = [0.5, 1, 1.5, 2];
const TRAIL_SEC = 2;

type ShapeFilter = 'phase' | 'zone' | 'mixed';
const PHASE_KEYS: ShapeKey[] = ['in_possession_all', 'out_of_possession_all', 'rest_defense', 'rest_attack'];
const ZONE_KEYS: ShapeKey[] = ['first_third_all', 'middle_third_all', 'final_third_all'];
const MIXED_ROWS: Array<{ label: string; keys: ShapeKey[] }> = [
  { label: '공격', keys: ['in_poss_first_third', 'in_poss_middle_third', 'in_poss_final_third'] },
  { label: '수비', keys: ['out_poss_first_third_low', 'out_poss_middle_third_mid', 'out_poss_final_third_high'] },
];
const THIRD_HEAD = ['수비 1/3', '중앙 1/3', '공격 1/3'];

/** Plays one pattern animation: time, play/pause, speed, loop. */
function usePlayback(duration: number, key: string | null) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const tRef = useRef(0);
  useEffect(() => {
    tRef.current = 0;
    setT(0);
    setPlaying(Boolean(key));
  }, [key]);
  useEffect(() => {
    if (!playing || !key) return;
    let raf = 0;
    let last = performance.now();
    const step = (now: number) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      let nt = tRef.current + dt * speed;
      if (nt > duration + 0.8) nt = 0; // short hold on the last frame, then loop
      tRef.current = nt;
      setT(Math.min(nt, duration));
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, duration, key]);
  const seek = (v: number) => {
    tRef.current = v;
    setT(v);
  };
  return { t, playing, setPlaying, speed, setSpeed, seek };
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

export const ReportViewer: React.FC = () => {
  const [report, setReport] = useState<TactixReport | null>(null);
  const [fileName, setFileName] = useState<string>('');
  const [errors, setErrors] = useState<string[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [filter, setFilter] = useState<ShapeFilter>('phase');
  const [shapeKey, setShapeKey] = useState<ShapeKey>('in_possession_all');
  const [category, setCategory] = useState<PatternKey>('build_up_first_third');
  const [patternId, setPatternId] = useState<string | null>(null);
  const [showTrail, setShowTrail] = useState(true);
  const [showArrows, setShowArrows] = useState(true);
  const boardRef = useRef<HTMLDivElement>(null);

  const accept = useCallback((data: unknown, name: string, persist = true) => {
    const res = validateReport(data);
    setErrors(res.errors);
    setWarnings(res.warnings);
    if (!res.ok || !res.report) return false;
    setReport(res.report);
    setFileName(name);
    setPatternId(null);
    setShapeKey('in_possession_all');
    setFilter('phase');
    const firstCat = PATTERN_KEYS.find((k) => res.report!.layer3_patterns[k]?.length) ?? 'build_up_first_third';
    setCategory(firstCat);
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({ name, data }));
      } catch {
        // too large for storage: the report still opens
      }
    }
    return true;
  }, []);

  // reopen the last report
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const { name, data } = JSON.parse(saved);
        accept(data, name, false);
      }
    } catch {
      // ignore
    }
  }, [accept]);

  const readFile = async (file: File) => {
    try {
      const text = await file.text();
      accept(JSON.parse(text), file.name);
    } catch (e: any) {
      setErrors([`JSON을 읽지 못했어요: ${e?.message ?? e}`]);
      setWarnings([]);
    }
  };

  const loadSample = async () => {
    try {
      const res = await fetch(SAMPLE_URL);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      accept(await res.json(), '샘플 리포트 (가상 경기)');
    } catch (e: any) {
      setErrors([`샘플을 불러오지 못했어요: ${e?.message ?? e}`]);
    }
  };

  const teamColor = report?.meta.team_color ?? tokens.home;
  const oppColor = report?.meta.opponent_color ?? tokens.away;
  const shape = report?.layer2_avg_shapes[shapeKey] ?? null;
  const patternsInCat: Pattern[] = report?.layer3_patterns[category] ?? [];
  const pattern = useMemo(() => {
    if (!report || !patternId) return null;
    for (const k of PATTERN_KEYS) {
      const p = report.layer3_patterns[k]?.find((q) => q.id === patternId);
      if (p) return p;
    }
    return null;
  }, [report, patternId]);
  const anim = pattern?.animation ?? null;
  const pb = usePlayback(anim?.duration_sec ?? 0, patternId);
  const frame = anim ? frameAt(anim.frames, pb.t) : null;

  const visibleAnns = useMemo(() => (anim && showArrows ? anim.annotations.filter((a) => pb.t >= a.from_t && pb.t <= a.to_t) : []), [anim, showArrows, pb.t]);
  const trails = useMemo(() => {
    if (!anim || !showTrail) return null;
    const home = new Map<string, number[]>();
    const ball: number[] = [];
    for (const f of anim.frames) {
      if (f.t < pb.t - TRAIL_SEC || f.t > pb.t) continue;
      for (const p of f.home) {
        const b = toBoard(p.x, p.y);
        const arr = home.get(p.id) ?? [];
        arr.push(b.x, b.y);
        home.set(p.id, arr);
      }
      if (f.ball) {
        const b = toBoard(f.ball[0], f.ball[1]);
        ball.push(b.x, b.y);
      }
    }
    if (frame) {
      for (const p of frame.home) {
        const b = toBoard(p.x, p.y);
        home.get(p.id)?.push(b.x, b.y);
      }
      if (frame.ball) {
        const b = toBoard(frame.ball[0], frame.ball[1]);
        ball.push(b.x, b.y);
      }
    }
    return { home, ball };
  }, [anim, showTrail, pb.t, frame]);

  const pickShape = (k: ShapeKey) => {
    setPatternId(null);
    setShapeKey(k);
  };
  const pickPattern = (id: string) => {
    setPatternId(id);
    if (window.innerWidth < 1024) boardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  // ------------------------------------------------------------------------------------------------
  const loader = (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        const f = e.dataTransfer.files?.[0];
        if (f) void readFile(f);
      }}
      className={`flex flex-wrap items-center gap-3 rounded-xl border border-dashed px-4 py-3 transition-colors duration-150 ease-out ${
        dragOver ? 'border-accent bg-accent/5' : 'border-line-strong'
      }`}
      data-testid="report-loader"
    >
      <FileJson size={18} strokeWidth={1.5} className="text-ink-2" />
      <span className="text-[13px] text-ink-2">
        <span className="font-mono text-ink">tactix_report.json</span> 파일을 여기에 끌어 놓거나 고르세요. 서버 없이 이 브라우저에서 열려요.
      </span>
      <div className="ml-auto flex items-center gap-2">
        <label className="btn-secondary btn-sm cursor-pointer">
          <Upload size={14} strokeWidth={1.5} />
          파일 고르기
          <input type="file" accept=".json,application/json" className="hidden" onChange={(e) => e.target.files?.[0] && readFile(e.target.files[0])} data-testid="report-file" />
        </label>
        <button type="button" className="btn-primary btn-sm" onClick={loadSample} data-testid="report-sample">
          샘플 리포트 보기
        </button>
      </div>
      {fileName && report && <span className="w-full text-[12px] text-muted">열린 파일: {fileName}</span>}
    </div>
  );

  const notes =
    errors.length > 0 || warnings.length > 0 ? (
      <div className={`rounded-xl border px-4 py-3 text-[13px] ${errors.length ? 'border-danger/40 text-[#ff8a8e]' : 'border-[#e5b84d]/40 text-[#f0cf7a]'}`} role="status">
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <span className="font-medium">{errors.length ? '이 파일은 리포트 형식이 아니에요' : '확인해 주세요'}</span>
            <ul className="list-disc pl-4">
              {(errors.length ? errors : warnings.slice(0, 5)).map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
            {!errors.length && warnings.length > 5 && <span className="text-[12px]">외 {warnings.length - 5}건</span>}
          </div>
          <button type="button" className="icon-btn h-6 w-6" aria-label="닫기" onClick={() => {
              setErrors([]);
              setWarnings([]);
            }}>
            <X size={14} strokeWidth={1.5} />
          </button>
        </div>
      </div>
    ) : null;

  if (!report) {
    return (
      <div className="flex flex-col gap-4">
        <AnalysisConsole onReport={accept} />
        {loader}
        {notes}
        <div className="panel flex flex-col items-center gap-3 px-6 py-16 text-center">
          <h2 className="text-[17px] font-semibold text-ink">전술 리포트 뷰어</h2>
          <p className="max-w-xl text-[13.5px] leading-relaxed text-ink-2">
            로컬 분석 스크립트(<span className="font-mono">scripts/analyze_local.py</span>)와 LLM 해석으로 만든 리포트를 열면 코치진 브리핑, 국면별 평균 배치, 반복 패턴 애니메이션을 바로 볼 수 있어요.
          </p>
          <button type="button" className="btn-primary" onClick={loadSample}>
            샘플 리포트 보기
          </button>
        </div>
      </div>
    );
  }

  const m = report.meta;
  return (
    <div className="flex flex-col gap-4" data-testid="report-viewer">
      <AnalysisConsole onReport={accept} />
        {loader}
      {notes}

      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="text-[20px] font-semibold text-ink">
          <span className="team-dot mr-2 h-2.5 w-2.5 align-middle" style={{ background: teamColor }} />
          {m.team_name}
          <span className="mx-2 text-ink-2">vs</span>
          <span className="team-dot mr-2 h-2.5 w-2.5 align-middle" style={{ background: oppColor }} />
          {m.opponent}
        </h2>
        <span className="truncate text-[12px] text-muted">{m.video_source}</span>
        {report.schema === 'tactix.raw/1' && <span className="chip" aria-pressed="false">LLM 해석 전</span>}
      </div>

      <Layer1Dashboard l1={report.layer1_identity} meta={m} color={teamColor} />

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
        {/* shared board: average shapes and pattern animations */}
        <div ref={boardRef} className="panel flex flex-col gap-3 p-4 lg:sticky lg:top-4 lg:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-ink" data-testid="board-title">
              {pattern ? pattern.title : `${SHAPE_LABEL[shapeKey]} 평균 배치`}
            </h3>
            {pattern ? (
              <button type="button" className="btn-ghost btn-sm" onClick={() => setPatternId(null)}>
                평균 배치로
              </button>
            ) : (
              <span className="text-[12px] tabular-nums text-muted">{shape?.sample_frames.toLocaleString()} 프레임</span>
            )}
          </div>
          <ReportBoard
            teamColor={teamColor}
            oppColor={oppColor}
            shape={pattern ? null : shape?.players ?? []}
            frame={frame}
            annotations={visibleAnns}
            trails={trails}
            showChannels={!pattern}
            caption={`↑ ${m.team_name} 공격 방향`}
          />
          {pattern && anim ? (
            <div className="flex flex-col gap-2" data-testid="player-controls">
              <div className="flex items-center gap-2">
                <button type="button" className="icon-btn" onClick={() => pb.setPlaying(!pb.playing)} aria-label={pb.playing ? '일시정지' : '재생'} data-testid="play-toggle">
                  {pb.playing ? <Pause size={18} strokeWidth={1.5} /> : <Play size={18} strokeWidth={1.5} />}
                </button>
                <button type="button" className="icon-btn" onClick={() => pb.seek(0)} aria-label="처음부터">
                  <RotateCcw size={16} strokeWidth={1.5} />
                </button>
                <input
                  type="range"
                  min={0}
                  max={anim.duration_sec}
                  step={0.05}
                  value={pb.t}
                  onChange={(e) => pb.seek(Number(e.target.value))}
                  className="flex-1 accent-[#62d6a8]"
                  aria-label="재생 위치"
                />
                <span className="w-16 text-right text-[12px] tabular-nums text-ink-2" data-testid="play-time">
                  {pb.t.toFixed(1)} / {anim.duration_sec.toFixed(0)}초
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="seg" role="group" aria-label="재생 속도">
                  {SPEEDS.map((s) => (
                    <button key={s} type="button" className="seg-btn tabular-nums" aria-pressed={pb.speed === s} onClick={() => pb.setSpeed(s)}>
                      {s}x
                    </button>
                  ))}
                </div>
                <button type="button" className="chip" aria-pressed={showTrail} onClick={() => setShowTrail((v) => !v)}>
                  이동 궤적
                </button>
                <button type="button" className="chip" aria-pressed={showArrows} onClick={() => setShowArrows((v) => !v)}>
                  패스·침투 화살표
                </button>
              </div>
              <p className="text-[12px] text-muted">반투명 점선 선수는 화면 밖이라 위치를 추정한 선수예요. 선수를 누르면 포지션 이름이 보여요.</p>
            </div>
          ) : (
            <p className="text-[12px] text-muted">점선 세로줄은 5채널(L · LHS · C · RHS · R) 구분선이에요. 선수를 누르면 포지션 이름이 보여요.</p>
          )}
        </div>

        <div className="flex flex-col gap-4 lg:col-span-7">
          {/* Layer 2 */}
          <section className="panel flex flex-col gap-4 p-5" aria-labelledby="layer2-title" data-testid="layer2">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="layer2-title" className="panel-title">
                Layer 2 · 평균 배치 탐색
              </h2>
              <div className="seg" role="tablist" aria-label="평균 배치 보기">
                {(
                  [
                    ['phase', '국면별'],
                    ['zone', '위치별'],
                    ['mixed', '국면×위치'],
                  ] as Array<[ShapeFilter, string]>
                ).map(([f, l]) => (
                  <button
                    key={f}
                    type="button"
                    role="tab"
                    className="seg-btn"
                    aria-pressed={filter === f}
                    aria-selected={filter === f}
                    onClick={() => {
                      setFilter(f);
                      pickShape(f === 'phase' ? PHASE_KEYS[0] : f === 'zone' ? ZONE_KEYS[1] : MIXED_ROWS[0].keys[1]);
                    }}
                  >
                    {l}
                  </button>
                ))}
              </div>
            </div>

            {filter === 'mixed' ? (
              <div className="grid grid-cols-[auto_1fr_1fr_1fr] gap-1.5" role="group" aria-label="국면×위치 6칸">
                <span />
                {THIRD_HEAD.map((h) => (
                  <span key={h} className="text-center text-[11px] text-muted">
                    {h}
                  </span>
                ))}
                {MIXED_ROWS.map((row) => (
                  <React.Fragment key={row.label}>
                    <span className="flex items-center pr-2 text-[12px] text-ink-2">{row.label}</span>
                    {row.keys.map((k) => (
                      <button
                        key={k}
                        type="button"
                        className="chip h-auto flex-col items-start justify-center gap-0.5 py-1.5"
                        aria-pressed={!pattern && shapeKey === k}
                        onClick={() => pickShape(k)}
                        data-testid={`shape-${k}`}
                      >
                        <span>{SHAPE_HINT[k]}</span>
                        <span className="text-[11px] tabular-nums opacity-80">{report.layer2_avg_shapes[k].closest_formation}</span>
                      </button>
                    ))}
                  </React.Fragment>
                ))}
              </div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {(filter === 'phase' ? PHASE_KEYS : ZONE_KEYS).map((k) => (
                  <button key={k} type="button" className="chip" aria-pressed={!pattern && shapeKey === k} onClick={() => pickShape(k)} title={SHAPE_HINT[k]} data-testid={`shape-${k}`}>
                    {SHAPE_LABEL[k]}
                  </button>
                ))}
              </div>
            )}

            {shape && (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-[auto_1fr]">
                <div className="flex flex-col items-start gap-1 rounded-xl border border-line bg-sunk px-4 py-3" data-testid="formation-badge">
                  <span className="label">근사 포메이션</span>
                  <span className="text-[26px] font-semibold leading-none tabular-nums" style={{ color: teamColor }}>
                    {shape.closest_formation || '–'}
                  </span>
                  {shape.formation_distance_m != null && <span className="text-[11px] tabular-nums text-muted">템플릿과 평균 {shape.formation_distance_m.toFixed(1)}m 차이</span>}
                  <span className="text-[11px] tabular-nums text-muted">{shape.sample_frames.toLocaleString()} 프레임 집계</span>
                </div>
                <div className="flex flex-col gap-2">
                  <p className="text-[13.5px] leading-relaxed text-ink" data-testid="shape-text">
                    {shape.detail_positioning_text || <span className="text-muted">(LLM 해석 전: 위치 해설이 비어 있어요)</span>}
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {shape.players.map((p) => (
                      <span key={p.slot} className="inline-flex items-center gap-1 text-[12px] text-muted" title={`${CHANNEL_KO[p.channel]} · 관측 ${Math.round(p.observed_ratio * 100)}%`}>
                        <PositionBadge position={p.slot} />
                        <span>{p.channel}</span>
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </section>

          {/* Layer 3 */}
          <section className="panel flex flex-col gap-4 p-5" aria-labelledby="layer3-title" data-testid="layer3">
            <h2 id="layer3-title" className="panel-title">
              Layer 3 · 반복 패턴
            </h2>
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="패턴 종류">
              {PATTERN_KEYS.map((k) => {
                const n = report.layer3_patterns[k]?.length ?? 0;
                return (
                  <button key={k} type="button" role="tab" className="chip gap-1.5" aria-pressed={category === k} aria-selected={category === k} onClick={() => setCategory(k)} disabled={!n}>
                    {PATTERN_LABEL[k]}
                    <span className="tabular-nums opacity-70">{n}</span>
                  </button>
                );
              })}
            </div>
            {patternsInCat.length === 0 ? (
              <p className="text-[13px] text-muted">이 종류는 반복 패턴으로 묶일 만큼 장면이 많지 않았어요.</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {patternsInCat.map((p, i) => {
                  const active = p.id === patternId;
                  return (
                    <li key={p.id}>
                      <button
                        type="button"
                        onClick={() => pickPattern(p.id)}
                        aria-pressed={active}
                        className={`flex w-full flex-col gap-2 rounded-xl border px-4 py-3 text-left transition-colors duration-150 ease-out ${
                          active ? 'border-accent/50 bg-accent/5' : 'border-line hover:border-line-strong hover:bg-raised/40'
                        }`}
                        data-testid={`pattern-${p.id}`}
                      >
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <span className="text-[14px] font-semibold text-ink">
                            <span className="mr-2 tabular-nums text-muted">{i + 1}</span>
                            {p.title}
                          </span>
                          <span className="text-[12px] tabular-nums text-ink-2">
                            {p.frequency_count}회 · {p.frequency_pct.toFixed(1)}%
                          </span>
                        </div>
                        <p className="whitespace-pre-line text-[13px] leading-relaxed text-ink-2">{p.tactical_description || '(LLM 해석 전: 패턴 해설이 비어 있어요)'}</p>
                        <div className="flex flex-wrap items-center gap-1">
                          {p.timestamps.slice(0, 12).map((ts) => (
                            <span key={ts} className="rounded bg-sunk px-1.5 py-0.5 font-mono text-[11px] text-muted">
                              {ts}
                            </span>
                          ))}
                          <span className="ml-auto inline-flex items-center gap-1 text-[12px]" style={{ color: active ? tokens.accent : tokens.ink2 }}>
                            <Play size={12} strokeWidth={1.8} />
                            {active ? '재생 중' : `${fmt(p.animation.duration_sec)} 애니메이션`}
                          </span>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};

export default ReportViewer;
