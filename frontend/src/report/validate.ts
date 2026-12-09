import { PATTERN_KEYS, SHAPE_KEYS, type TactixReport } from './types';

export interface ValidationResult {
  ok: boolean;
  errors: string[];
  warnings: string[];
  report: TactixReport | null;
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const isStr = (v: unknown): v is string => typeof v === 'string';
const isPoint = (v: unknown) => Array.isArray(v) && v.length === 2 && isNum(v[0]) && isNum(v[1]);

/**
 * Checks a tactix_report.json in the browser (the same rules as scripts/validate_report.py, without a
 * schema library). Errors stop the viewer; warnings (empty briefing text, raw analysis) only show a note.
 */
export function validateReport(data: unknown): ValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  const err = (m: string) => errors.push(m);
  const d = data as any;
  if (!d || typeof d !== 'object') return { ok: false, errors: ['JSON 객체가 아니에요'], warnings, report: null };

  if (d.schema !== 'tactix.report/1' && d.schema !== 'tactix.raw/1') err('schema 값이 tactix.report/1 이 아니에요');
  if (d.schema === 'tactix.raw/1') warnings.push('LLM 해석 전 분석 결과(raw_analysis.json)예요. 브리핑 문장이 비어 있을 수 있어요.');

  const m = d.meta;
  if (!m || typeof m !== 'object') err('meta가 없어요');
  else {
    for (const k of ['team_name', 'opponent', 'video_source']) if (!isStr(m[k])) err(`meta.${k} 가 문자열이 아니에요`);
    if (m.camera_type !== 'tactical_cam' && m.camera_type !== 'broadcast') err('meta.camera_type 은 tactical_cam 또는 broadcast 여야 해요');
    if (!isNum(m.analyzed_minutes)) err('meta.analyzed_minutes 가 숫자가 아니에요');
    if (!isNum(m.avg_observed_players)) err('meta.avg_observed_players 가 숫자가 아니에요');
  }

  const l1 = d.layer1_identity;
  if (!l1 || typeof l1 !== 'object') err('layer1_identity 가 없어요');
  else {
    const ax = l1.tactical_axes;
    if (!ax || !isNum(ax.control_chaos) || !isNum(ax.high_deep)) err('layer1_identity.tactical_axes 숫자가 없어요');
    else if (Math.abs(ax.control_chaos) > 100 || Math.abs(ax.high_deep) > 100) err('tactical_axes 값은 -100..100 이어야 해요');
    const bm = l1.block_metrics;
    if (!bm || !isNum(bm.avg_defensive_line_m) || !isNum(bm.vertical_compactness_m) || !isNum(bm.horizontal_width_m)) err('layer1_identity.block_metrics 숫자가 없어요');
    else if (!Array.isArray(bm.channel_usage_pct) || bm.channel_usage_pct.length !== 5 || !bm.channel_usage_pct.every(isNum)) err('channel_usage_pct 는 숫자 5개 [L, LHS, C, RHS, R] 여야 해요');
    if (!Array.isArray(l1.slot_hubs)) err('slot_hubs 가 배열이 아니에요');
    if (!Array.isArray(l1.executive_summary) || l1.executive_summary.length !== 3) err('executive_summary 는 3줄이어야 해요');
    else if (l1.executive_summary.some((s: unknown) => !isStr(s) || !s.trim())) warnings.push('1분 요약에 빈 줄이 있어요');
  }

  const l2 = d.layer2_avg_shapes;
  if (!l2 || typeof l2 !== 'object') err('layer2_avg_shapes 가 없어요');
  else {
    for (const k of SHAPE_KEYS) {
      const s = l2[k];
      if (!s) {
        err(`layer2_avg_shapes.${k} 가 없어요`);
        continue;
      }
      if (!Array.isArray(s.players)) err(`${k}.players 가 배열이 아니에요`);
      else
        s.players.forEach((p: any, i: number) => {
          if (!isStr(p.slot) || !isNum(p.x) || !isNum(p.y)) err(`${k}.players[${i}] 에 slot/x/y 가 없어요`);
          else if (p.x < 0 || p.x > 100 || p.y < 0 || p.y > 100) err(`${k}.players[${i}] 좌표는 0..100 이어야 해요`);
        });
      if (!isStr(s.detail_positioning_text) || !s.detail_positioning_text.trim()) warnings.push(`${k}: 위치 해설이 비어 있어요`);
    }
  }

  const l3 = d.layer3_patterns;
  if (!l3 || typeof l3 !== 'object') err('layer3_patterns 가 없어요');
  else {
    for (const k of PATTERN_KEYS) {
      const arr = l3[k];
      if (!Array.isArray(arr)) {
        err(`layer3_patterns.${k} 가 배열이 아니에요`);
        continue;
      }
      arr.forEach((p: any, i: number) => {
        const where = `${k}[${i}]`;
        if (!isStr(p.id) || !isStr(p.title)) err(`${where} 에 id/title 이 없어요`);
        if (!isNum(p.frequency_count) || !isNum(p.frequency_pct)) err(`${where} 빈도 숫자가 없어요`);
        if (!Array.isArray(p.timestamps)) err(`${where}.timestamps 가 배열이 아니에요`);
        if (!isStr(p.tactical_description) || !p.tactical_description.trim()) warnings.push(`${where}: 패턴 해설이 비어 있어요`);
        const a = p.animation;
        if (!a || !isNum(a.fps) || a.fps <= 0 || !isNum(a.duration_sec) || !Array.isArray(a.frames) || a.frames.length < 2) {
          err(`${where}.animation 에 fps/duration_sec/frames(2개 이상) 가 필요해요`);
          return;
        }
        let prevT = -Infinity;
        a.frames.forEach((f: any, j: number) => {
          if (!isNum(f.t) || f.t < prevT) err(`${where}.frames[${j}].t 가 시간 순서가 아니에요`);
          prevT = f.t;
          if (f.ball !== null && !isPoint(f.ball)) err(`${where}.frames[${j}].ball 은 [x, y] 또는 null 이어야 해요`);
          for (const side of ['home', 'away'])
            if (!Array.isArray(f[side]) || f[side].some((pl: any) => !isStr(pl.id) || !isNum(pl.x) || !isNum(pl.y))) err(`${where}.frames[${j}].${side} 형식이 맞지 않아요`);
        });
        if (!Array.isArray(a.annotations)) err(`${where}.animation.annotations 가 배열이 아니에요`);
        else
          a.annotations.forEach((an: any, j: number) => {
            if (!['pass', 'run', 'press_zone'].includes(an.type) || !Array.isArray(an.coords) || an.coords.length < 2 || !an.coords.every(isPoint))
              err(`${where}.annotations[${j}] 형식이 맞지 않아요`);
          });
      });
    }
  }

  // keep the list readable: a broken file can produce hundreds of the same error
  const uniq = Array.from(new Set(errors));
  return { ok: uniq.length === 0, errors: uniq.slice(0, 12), warnings: Array.from(new Set(warnings)), report: uniq.length ? null : (d as TactixReport) };
}

/** Position of every player at time t (linear interpolation between animation frames). */
export function frameAt(frames: TactixReport['layer3_patterns'][keyof TactixReport['layer3_patterns']][number]['animation']['frames'], t: number) {
  if (!frames.length) return null;
  if (t <= frames[0].t) return frames[0];
  const last = frames[frames.length - 1];
  if (t >= last.t) return last;
  let lo = 0;
  let hi = frames.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t <= t) lo = mid;
    else hi = mid;
  }
  const a = frames[lo];
  const b = frames[hi];
  const w = (t - a.t) / Math.max(1e-6, b.t - a.t);
  const lerpSide = (sa: typeof a.home, sb: typeof b.home) => {
    const byId = new Map(sb.map((p) => [p.id, p]));
    return sa.map((p) => {
      const q = byId.get(p.id);
      if (!q) return p;
      return { id: p.id, x: p.x + (q.x - p.x) * w, y: p.y + (q.y - p.y) * w, status: w < 0.5 ? p.status : q.status };
    });
  };
  const ball: [number, number] | null =
    a.ball && b.ball ? [a.ball[0] + (b.ball[0] - a.ball[0]) * w, a.ball[1] + (b.ball[1] - a.ball[1]) * w] : (w < 0.5 ? a.ball : b.ball);
  return { t, ball, home: lerpSide(a.home, b.home), away: lerpSide(a.away, b.away) };
}
