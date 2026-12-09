import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Arrow, Circle, Group, Layer, Line, Rect, Stage, Text } from 'react-konva';
import { getPositionKo } from '../data/positions';
import { useElementWidth } from '../hooks/useElementWidth';
import { tokens } from '../theme/tokens';
import { CHANNEL_EDGES_PCT, type Annotation, type AnimFrame, type ShapePlayer } from './types';

/** Portrait board, own goal at the bottom, the analysed team attacks upwards (same frame as the studio board). */
const W = 540;
const H = 790;
const BOX = { x: 66.5, y: 96, w: 407, h: 628.5 };
const LINE = 'rgba(255,255,255,0.72)';

/** report coordinates (0..100, x = length, y = width) -> board pixels */
export function toBoard(x: number, y: number): { x: number; y: number } {
  const cx = Math.max(-2, Math.min(102, x));
  const cy = Math.max(-2, Math.min(102, y));
  return { x: BOX.x + (cy / 100) * BOX.w, y: BOX.y + (1 - cx / 100) * BOX.h };
}
const M = (xm: number, ym: number) => toBoard((xm / 105) * 100, (ym / 68) * 100);
const PX_PER_M = BOX.h / 105;

function markings(): number[][] {
  const rect = (x0: number, y0: number, x1: number, y1: number) => [M(x0, y0), M(x1, y0), M(x1, y1), M(x0, y1), M(x0, y0)].flatMap((p) => [p.x, p.y]);
  return [
    rect(0, 0, 105, 68),
    [M(52.5, 0), M(52.5, 68)].flatMap((p) => [p.x, p.y]),
    rect(0, 13.84, 16.5, 54.16),
    rect(105 - 16.5, 13.84, 105, 54.16),
    rect(0, 24.84, 5.5, 43.16),
    rect(105 - 5.5, 24.84, 105, 43.16),
  ];
}
const MARKINGS = markings();

interface Pos {
  x: number;
  y: number;
  a: number;
}

/** Smoothly moves markers to a new average shape (morphing); markers that leave fade out. */
function useMorph(target: ShapePlayer[] | null, ms = 650): Map<string, Pos> {
  const [shown, setShown] = useState<Map<string, Pos>>(new Map());
  const shownRef = useRef(shown);
  shownRef.current = shown;
  useEffect(() => {
    if (!target) return;
    const from = new Map(shownRef.current);
    const to = new Map<string, Pos>(target.map((p) => [p.slot, { x: p.x, y: p.y, a: 1 }]));
    for (const [k, v] of from) if (!to.has(k)) to.set(k, { ...v, a: 0 });
    for (const [k, v] of to) if (!from.has(k)) from.set(k, { ...v, a: 0 });
    const reduce = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const k = reduce ? 1 : Math.min(1, (now - t0) / ms);
      const e = 1 - Math.pow(1 - k, 3); // ease-out cubic
      const next = new Map<string, Pos>();
      for (const [id, b] of to) {
        const a = from.get(id)!;
        const p = { x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e, a: a.a + (b.a - a.a) * e };
        if (k < 1 || p.a > 0.01) next.set(id, p);
      }
      setShown(next);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target, ms]);
  return shown;
}

export interface ReportBoardProps {
  teamColor: string;
  oppColor: string;
  /** average shape mode */
  shape?: ShapePlayer[] | null;
  /** pattern animation mode */
  frame?: AnimFrame | null;
  annotations?: Annotation[];
  trails?: { home: Map<string, number[]>; ball: number[] } | null;
  showChannels?: boolean;
  caption?: string;
}

export const ReportBoard: React.FC<ReportBoardProps> = ({ teamColor, oppColor, shape, frame, annotations = [], trails, showChannels = false, caption }) => {
  const [wrapRef, width] = useElementWidth<HTMLDivElement>();
  const scale = width > 0 ? Math.min(1.25, width / W) : 1;
  const morphed = useMorph(frame ? null : shape ?? null);
  const [popover, setPopover] = useState<{ slot: string; x: number; y: number } | null>(null);

  useEffect(() => setPopover(null), [shape, frame?.t === 0]);

  const stripes = useMemo(
    () =>
      Array.from({ length: 6 }).map((_, i) => {
        const a = M((105 / 12) * (i * 2), 0);
        const b = M((105 / 12) * (i * 2 + 1), 68);
        return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y) };
      }),
    [],
  );

  const homeMarkers: Array<{ id: string; x: number; y: number; alpha: number; dashed: boolean }> = frame
    ? frame.home.map((p) => ({ id: p.id, x: p.x, y: p.y, alpha: 1, dashed: p.status === 'inferred' }))
    : Array.from(morphed.entries()).map(([id, p]) => {
        const obs = shape?.find((s) => s.slot === id)?.observed_ratio ?? 1;
        return { id, x: p.x, y: p.y, alpha: p.a, dashed: obs < 0.35 };
      });

  const openPopover = (id: string, x: number, y: number) => {
    const b = toBoard(x, y);
    setPopover((cur) => (cur?.slot === id ? null : { slot: id, x: b.x * scale, y: b.y * scale }));
  };

  return (
    <div ref={wrapRef} className="relative w-full select-none" data-testid="report-board">
      <Stage
        width={W * scale}
        height={H * scale}
        scaleX={scale}
        scaleY={scale}
        onClick={(e) => {
          if (e.target === e.target.getStage()) setPopover(null);
        }}
      >
        <Layer listening={false}>
          <Rect x={0} y={0} width={W} height={H} fill={tokens.board.surround} />
          <Rect x={BOX.x} y={BOX.y} width={BOX.w} height={BOX.h} fill={tokens.board.grass} />
          {stripes.map((s, i) => (
            <Rect key={i} x={s.x} y={s.y} width={s.w} height={s.h} fill={tokens.board.stripe} />
          ))}
          {showChannels &&
            CHANNEL_EDGES_PCT.map((e, i) => {
              const a = toBoard(0, e);
              const b = toBoard(100, e);
              return <Line key={i} points={[a.x, a.y, b.x, b.y]} stroke="rgba(255,255,255,0.28)" strokeWidth={1} dash={[4, 6]} />;
            })}
          {showChannels &&
            ['L', 'LHS', 'C', 'RHS', 'R'].map((c, i) => {
              const edges = [0, ...CHANNEL_EDGES_PCT, 100];
              const mid = toBoard(100, (edges[i] + edges[i + 1]) / 2);
              return <Text key={c} x={mid.x - 30} y={BOX.y - 20} width={60} align="center" text={c} fill={tokens.muted} fontSize={11} fontFamily={tokens.font} />;
            })}
          {MARKINGS.map((pts, i) => (
            <Line key={i} points={pts} stroke={LINE} strokeWidth={1.4} lineJoin="round" />
          ))}
          {(() => {
            const c = M(52.5, 34);
            return (
              <>
                <Circle x={c.x} y={c.y} radius={9.15 * PX_PER_M} stroke={LINE} strokeWidth={1.4} />
                <Circle x={c.x} y={c.y} radius={2} fill={LINE} />
              </>
            );
          })()}
          <Text x={BOX.x} y={BOX.y + BOX.h + 16} width={BOX.w} align="center" text={caption ?? '↑ 공격 방향'} fill={tokens.muted} fontSize={12} fontFamily={tokens.font} />
        </Layer>

        <Layer listening={false}>
          {annotations.map((a, i) => {
            const pts = a.coords.flatMap(([x, y]) => {
              const p = toBoard(x, y);
              return [p.x, p.y];
            });
            const end = toBoard(a.coords[a.coords.length - 1][0], a.coords[a.coords.length - 1][1]);
            if (a.type === 'press_zone')
              return (
                <Group key={i}>
                  <Line points={pts} closed fill="rgba(98,214,168,0.14)" stroke={tokens.accent} strokeWidth={1.2} dash={[5, 4]} />
                  {a.label && <Text x={pts[0] + 4} y={pts[1] - 16} text={a.label} fill={tokens.accent} fontSize={11} fontFamily={tokens.font} />}
                </Group>
              );
            const isPass = a.type === 'pass';
            return (
              <Group key={i}>
                <Arrow
                  points={pts}
                  tension={isPass ? 0 : 0.4}
                  stroke={isPass ? '#ffffff' : teamColor}
                  fill={isPass ? '#ffffff' : teamColor}
                  strokeWidth={isPass ? 1.8 : 2}
                  dash={isPass ? undefined : [6, 5]}
                  pointerLength={8}
                  pointerWidth={7}
                  opacity={0.9}
                />
                {a.label && <Text x={end.x + 6} y={end.y - 6} text={a.label} fill="rgba(255,255,255,0.88)" fontSize={11} fontFamily={tokens.font} />}
              </Group>
            );
          })}
          {trails &&
            Array.from(trails.home.entries()).map(([id, pts]) =>
              pts.length >= 4 ? <Line key={`tr-${id}`} points={pts} stroke={teamColor} strokeWidth={2} opacity={0.32} lineCap="round" lineJoin="round" /> : null,
            )}
          {trails && trails.ball.length >= 4 && <Line points={trails.ball} stroke="#ffffff" strokeWidth={2} opacity={0.45} lineCap="round" dash={[2, 4]} />}
        </Layer>

        <Layer>
          {frame?.away.map((p) => {
            const b = toBoard(p.x, p.y);
            const inferred = p.status === 'inferred';
            return (
              <Circle
                key={`a-${p.id}`}
                x={b.x}
                y={b.y}
                radius={9}
                fill={inferred ? undefined : oppColor}
                stroke={oppColor}
                strokeWidth={inferred ? 1.4 : 0}
                dash={inferred ? [3, 3] : undefined}
                opacity={inferred ? 0.5 : 0.95}
                listening={false}
              />
            );
          })}
          {homeMarkers.map((p) => {
            const b = toBoard(p.x, p.y);
            return (
              <Group
                key={`h-${p.id}`}
                x={b.x}
                y={b.y}
                opacity={p.alpha * (p.dashed ? 0.55 : 1)}
                onClick={() => openPopover(p.id, p.x, p.y)}
                onTap={() => openPopover(p.id, p.x, p.y)}
                onMouseEnter={(e) => {
                  const c = e.target.getStage()?.container();
                  if (c) c.style.cursor = 'pointer';
                }}
                onMouseLeave={(e) => {
                  const c = e.target.getStage()?.container();
                  if (c) c.style.cursor = 'default';
                }}
              >
                <Circle radius={15} fill={p.dashed ? undefined : teamColor} stroke={teamColor} strokeWidth={p.dashed ? 1.6 : 0} dash={p.dashed ? [4, 3] : undefined} />
                <Text
                  x={-15}
                  y={-5.5}
                  width={30}
                  align="center"
                  text={p.id}
                  fontSize={p.id.length > 3 ? 8.5 : 10}
                  fontStyle="600"
                  fontFamily={tokens.font}
                  fill={p.dashed ? teamColor : tokens.board.markerText}
                />
              </Group>
            );
          })}
          {frame?.ball && (() => {
            const b = toBoard(frame.ball[0], frame.ball[1]);
            return <Circle x={b.x} y={b.y} radius={5.5} fill="#ffffff" stroke="#0b1510" strokeWidth={1.5} listening={false} />;
          })()}
        </Layer>
      </Stage>
      {popover && (
        <div
          role="dialog"
          aria-label={`${popover.slot} 포지션 이름`}
          className="pointer-events-none absolute z-20 -translate-x-1/2 rounded-lg border border-line bg-raised px-3 py-1.5 text-[13px] text-ink shadow-lg"
          style={{ left: popover.x, top: popover.y + 20 * scale }}
        >
          <span className="font-medium">{popover.slot}</span> <span className="text-ink-2">· {getPositionKo(popover.slot)}</span>
        </div>
      )}
    </div>
  );
};
