/**
 * Analysis insights (tactical_metrics.insights): four briefings per team, each with a short text, the numbers
 * behind it and the data for a diagram. Built from the v3 blocks (phases, turnovers, settled formations,
 * possession timeline) plus the ball track.
 *
 *   1 structure   settled shape in attack and in defence: system, width, length, height
 *   2 entries     how the ball gets into the final third: left / centre / right lane
 *   3 hubs        who the build-up runs through: passes between team-mates (pass network)
 *   4 transitions turnovers by zone, counters and how fast the team gets back
 *
 * Every sentence states what the data shows; nothing is inferred beyond it.
 */
import type { TrackRow } from '../store/projectStore';
import { buildTrackIndex, passesInRange, sampleSeries } from './boardData';
import { PHASE_CONFIG } from './phaseConfig';

type Side = 'home' | 'away';
const TEAM_NAME: Record<Side, string> = { home: '우리팀', away: '상대팀' };

export interface Insight {
  id: 'structure' | 'entries' | 'hubs' | 'transitions';
  title: string;
  summary_text: string;
  metrics: Record<string, number | string | null>;
  diagram_data: any;
}

const r1 = (v: number) => Math.round(v * 10) / 10;
const pct = (a: number, b: number) => (b > 0 ? Math.round((100 * a) / b) : 0);

function shapeStats(sf: any) {
  const ps: any[] = sf?.players ?? [];
  const field = ps.filter((p) => !p.is_gk);
  if (field.length < 4) return null;
  const xs = field.map((p) => p.x);
  const ys = field.map((p) => p.y);
  return {
    shape: sf.shape as string | null,
    width: r1(Math.max(...ys) - Math.min(...ys)),
    length: r1(Math.max(...xs) - Math.min(...xs)),
    height: r1(sf.centroid?.x ?? xs.reduce((s, v) => s + v, 0) / xs.length),
    backLine: r1(Math.min(...xs)),
    seconds: sf.seconds_used ?? null,
    fallback: !!sf.fallback,
  };
}

/** Player label for texts: number and position when known. */
function playerName(metrics: any, side: Side, key: string) {
  const tid = Number(key.split('#')[1]);
  const p = (metrics?.teams?.[side]?.player_avg_positions ?? []).find((q: any) => (q.track_ids ?? []).includes(tid));
  if (!p) return `인식 번호 ${tid}`;
  if (p.name) return p.name;
  const num = p.jersey_num ? `${p.jersey_num}번` : `인식 번호 ${tid}`;
  return p.primary_position ? `${num}(${p.primary_position})` : num;
}

export function buildInsights(metrics: any, tracks: TrackRow[], projectState: any): Record<Side, Insight[]> {
  const out = { home: [] as Insight[], away: [] as Insight[] };
  if (!metrics?.teams) return out;
  const tl = metrics.possession_timeline;
  const index = buildTrackIndex(tracks);
  const homeDir = projectState?.periods?.[0]?.home_attack_direction ?? 'ltr';
  const ts: number[] = tl && !tl.compressed ? tl.t ?? [] : [];
  const ballAt = (t: number) => (index.ball ? sampleSeries(index.ball, t, 0.8, 0.5) : null);
  const allPasses = passesInRange(tl, index.ball, -1, Infinity);

  for (const side of ['home', 'away'] as Side[]) {
    const tm = metrics.teams[side] ?? {};
    const name = TEAM_NAME[side];
    const flip = (homeDir === 'rtl') === (side === 'home');
    const toTeam = (x: number, y: number): [number, number] => (flip ? [105 - x, 68 - y] : [x, y]);

    // ---- 1 structure ---------------------------------------------------------------------
    const att = shapeStats(tm.settled_formations?.attack);
    const def = shapeStats(tm.settled_formations?.defense);
    let s1 = '';
    if (att && def) {
      s1 =
        `${name}은 공격할 때 ${att.shape ?? '형태 미확정'} 구조로 폭 ${att.width}m, 길이 ${att.length}m를 쓰고 팀 무게중심이 자기 골라인에서 ${att.height}m 지점에 있어요. ` +
        `수비할 때는 ${def.shape ?? '형태 미확정'} 블록으로 폭을 ${def.width}m로 ${def.width < att.width ? '좁히고' : '유지하고'}, 무게중심을 ${def.height}m 지점까지 ${def.height < att.height ? `${r1(att.height - def.height)}m 내려요` : '유지해요'}. ` +
        `수비 시 최후방 라인은 골라인에서 ${def.backLine}m예요.`;
      if (att.fallback || def.fallback) s1 += ' 정돈된 장면이 짧아 가장 정돈된 장면 30%로 계산했어요.';
    } else {
      s1 = `${name}의 정돈된 공격·수비 장면이 부족해 구조를 계산하지 못했어요.`;
    }
    out[side].push({
      id: 'structure',
      title: '국면별 구조',
      summary_text: s1,
      metrics: {
        attack_shape: att?.shape ?? null,
        defense_shape: def?.shape ?? null,
        attack_width_m: att?.width ?? null,
        defense_width_m: def?.width ?? null,
        attack_length_m: att?.length ?? null,
        defense_length_m: def?.length ?? null,
        attack_height_m: att?.height ?? null,
        defense_height_m: def?.height ?? null,
      },
      diagram_data: { attack: tm.settled_formations?.attack?.players ?? [], defense: tm.settled_formations?.defense?.players ?? [] },
    });

    // ---- 2 entries into the final third -----------------------------------------------------
    const lanes = { left: 0, center: 0, right: 0 };
    const entries: Array<{ t: number; x0: number; y0: number; x1: number; y1: number; lane: keyof typeof lanes }> = [];
    let prev: [number, number] | null = null;
    let prevT = -Infinity;
    let lastEntryT = -Infinity;
    for (let i = 0; i < ts.length; i++) {
      if (tl.confirmed_owner?.[i] !== side) {
        prev = null;
        continue;
      }
      const b = ballAt(ts[i]);
      if (!b || b.ghost) continue;
      const cur = toTeam(b.x, b.y);
      if (prev && prev[0] < 70 && cur[0] >= 70 && ts[i] - prevT < 1.5 && ts[i] - lastEntryT > 3) {
        const lane = cur[1] < 68 / 3 ? 'left' : cur[1] > (2 * 68) / 3 ? 'right' : 'center';
        lanes[lane]++;
        // where the move came from: ball position 3 s earlier in the same possession
        let k = i;
        while (k > 0 && ts[i] - ts[k - 1] <= 3 && tl.confirmed_owner?.[k - 1] === side) k--;
        const b0 = ballAt(ts[k]);
        const from = b0 ? toTeam(b0.x, b0.y) : prev;
        entries.push({ t: ts[i], x0: from[0], y0: from[1], x1: cur[0], y1: cur[1], lane });
        lastEntryT = ts[i];
      }
      prev = cur;
      prevT = ts[i];
    }
    const nEntries = entries.length;
    const laneKo = { left: '왼쪽', center: '중앙', right: '오른쪽' } as const;
    const topLane = (Object.keys(lanes) as Array<keyof typeof lanes>).sort((a, b) => lanes[b] - lanes[a])[0];
    const s2 = nEntries
      ? `${name}은 공을 가진 상태로 상대 진영 마지막 3분의 1에 ${nEntries}번 들어갔어요. ` +
        `${laneKo[topLane]} 길이 ${lanes[topLane]}번(${pct(lanes[topLane], nEntries)}%)으로 가장 많았고, 왼쪽 ${lanes.left} · 중앙 ${lanes.center} · 오른쪽 ${lanes.right}번이에요.`
      : `${name}이 공을 가진 채 마지막 3분의 1에 들어간 장면이 없어요.`;
    out[side].push({
      id: 'entries',
      title: '공격 패턴과 진입 경로',
      summary_text: s2,
      metrics: { final_third_entries: nEntries, left: lanes.left, center: lanes.center, right: lanes.right, main_lane: nEntries ? laneKo[topLane] : null },
      diagram_data: { lanes, entries },
    });

    // ---- 3 build-up hubs (pass network) -----------------------------------------------------
    const passes = allPasses.filter((p) => p.team === side);
    const edges = new Map<string, number>();
    const involvement = new Map<string, number>();
    for (const p of passes) {
      const k = `${p.from}>${p.to}`;
      edges.set(k, (edges.get(k) ?? 0) + 1);
      involvement.set(p.from, (involvement.get(p.from) ?? 0) + 1);
      involvement.set(p.to, (involvement.get(p.to) ?? 0) + 1);
    }
    const hubs = Array.from(involvement.entries()).sort((a, b) => b[1] - a[1]).slice(0, 3);
    const nodes: Array<{ key: string; x: number; y: number; n: number; label: string }> = [];
    const posOf = (key: string): [number, number] | null => {
      const sp = (tm.settled_formations?.attack?.players ?? []).find((p: any) => p.key === key);
      if (sp) return [sp.x, sp.y];
      const tid = Number(key.split('#')[1]);
      const pa = (tm.player_avg_positions ?? []).find((q: any) => (q.track_ids ?? []).includes(tid));
      if (pa && pa.in_poss_x != null) return [pa.in_poss_x, pa.in_poss_y];
      if (pa) return [pa.avg_x, pa.avg_y];
      return null;
    };
    for (const [key, n] of involvement) {
      const p = posOf(key);
      if (!p) continue;
      const pa = (tm.player_avg_positions ?? []).find((q: any) => (q.track_ids ?? []).includes(Number(key.split('#')[1])));
      nodes.push({ key, x: p[0], y: p[1], n, label: pa?.jersey_num ? String(pa.jersey_num) : pa?.primary_position ?? '' });
    }
    const backPasses = passes.filter((p) => {
      const a = toTeam(p.x0, p.y0);
      const b = toTeam(p.x1, p.y1);
      return b[0] < a[0] - 2;
    }).length;
    const s3 = passes.length
      ? `팀 동료끼리 이어진 패스 ${passes.length}개 중 ${name}의 빌드업은 ${hubs.map(([k, n]) => `${playerName(metrics, side, k)} ${n}회`).join(', ')}를 가장 많이 거쳤어요. ` +
        `뒤로 돌린 패스는 ${backPasses}개(${pct(backPasses, passes.length)}%)예요.`
      : `${name}의 패스 연결을 찾지 못했어요. 공이 보이는 장면이 적으면 패스가 잡히지 않아요.`;
    out[side].push({
      id: 'hubs',
      title: '빌드업 허브',
      summary_text: s3,
      metrics: { passes: passes.length, back_passes: backPasses, hub_1: hubs[0] ? playerName(metrics, side, hubs[0][0]) : null, hub_1_involvements: hubs[0]?.[1] ?? null },
      diagram_data: { nodes, edges: Array.from(edges.entries()).map(([k, n]) => ({ from: k.split('>')[0], to: k.split('>')[1], n })) },
    });

    // ---- 4 transitions and pressing --------------------------------------------------------
    const tos: any[] = tm.turnovers ?? [];
    const won = tos.filter((e) => e.kind === 'won');
    const lost = tos.filter((e) => e.kind === 'lost');
    const byZone = (list: any[]) => ({ low: list.filter((e) => e.zone === 'low').length, mid: list.filter((e) => e.zone === 'mid').length, high: list.filter((e) => e.zone === 'high').length });
    const wonZ = byZone(won);
    const lostZ = byZone(lost);
    const phases: string[] = Array.isArray(tm.phases_per_frame) && typeof tm.phases_per_frame[0] === 'string' ? tm.phases_per_frame : [];
    const runs = (ph: string) => {
      const out2: Array<[number, number]> = [];
      for (let i = 0; i < phases.length; i++) {
        if (phases[i] !== ph) continue;
        let j = i;
        while (j + 1 < phases.length && phases[j + 1] === ph) j++;
        out2.push([ts[i] ?? 0, ts[Math.min(j + 1, ts.length - 1)] ?? 0]);
        i = j;
      }
      return out2;
    };
    const defRuns = runs('defensive_transition');
    const attRuns = runs('attacking_transition');
    const avgDef = defRuns.length ? r1(defRuns.reduce((s, [a, b]) => s + (b - a), 0) / defRuns.length) : null;
    let counters = 0;
    for (const [a, b] of attRuns) {
      const ba = ballAt(a);
      const bb = ballAt(b);
      if (ba && bb && toTeam(bb.x, bb.y)[0] - toTeam(ba.x, ba.y)[0] >= PHASE_CONFIG.attack_transition_advance_m) counters++;
    }
    const zoneKo = { low: '자기 진영(0~35m)', mid: '중원(35~70m)', high: '상대 진영(70~105m)' } as const;
    const topWon = (Object.keys(wonZ) as Array<keyof typeof wonZ>).sort((a, b) => wonZ[b] - wonZ[a])[0];
    let s4 = won.length
      ? `${name}은 공을 ${won.length}번 빼앗았고 ${zoneKo[topWon]}에서 ${wonZ[topWon]}번으로 가장 많았어요(높은 지역 ${wonZ.high}번). `
      : `${name}이 공을 빼앗은 장면은 없어요. `;
    s4 += lost.length ? `빼앗긴 건 ${lost.length}번이에요. ` : '';
    if (attRuns.length) s4 += `탈취 뒤 공격 전환은 ${attRuns.length}번이고 그중 ${counters}번은 ${PHASE_CONFIG.attack_transition_advance_m}m 이상 전진했어요. `;
    if (avgDef != null) s4 += `공을 잃은 뒤 수비 전환(7명이 공 뒤로 돌아오거나 ${PHASE_CONFIG.transition_max_sec}초가 지날 때까지)은 평균 ${avgDef}초였어요.`;
    out[side].push({
      id: 'transitions',
      title: '전환과 압박',
      summary_text: s4.trim(),
      metrics: {
        turnovers_won: won.length,
        turnovers_lost: lost.length,
        won_high: wonZ.high,
        won_mid: wonZ.mid,
        won_low: wonZ.low,
        attacking_transitions: attRuns.length,
        counters,
        avg_defensive_transition_sec: avgDef,
      },
      diagram_data: { won: won.map((e) => ({ x: e.x_team, y: e.y_team, zone: e.zone })), lost: lost.map((e) => ({ x: e.x_team, y: e.y_team, zone: e.zone })), wonZ, lostZ },
    });
  }
  return out;
}

// ------------------------------------------------------------------------------------------------
// Canvas diagrams (portrait pitch, the team attacks upwards)
// ------------------------------------------------------------------------------------------------

export interface DiagramColors {
  team: string;
  other: string;
  accent: string;
  danger: string;
  grass: string;
  line: string;
  text: string;
  font: string;
}

export function drawInsightDiagram(ctx: CanvasRenderingContext2D, ins: Insight, w: number, h: number, c: DiagramColors) {
  const pad = 14;
  const ph = h - pad * 2;
  const pw = Math.min(w - pad * 2, (ph * 68) / 105);
  const ox = (w - pw) / 2;
  const oy = pad;
  const P = (x: number, y: number) => [ox + (y / 68) * pw, oy + (1 - x / 105) * ph] as const;
  const m = pw / 68;

  ctx.save();
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = c.grass;
  ctx.beginPath();
  ctx.roundRect(ox, oy, pw, ph, 6);
  ctx.fill();
  ctx.strokeStyle = c.line;
  ctx.lineWidth = 1;
  ctx.strokeRect(ox, oy, pw, ph);
  ctx.beginPath();
  ctx.moveTo(ox, oy + ph / 2);
  ctx.lineTo(ox + pw, oy + ph / 2);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(ox + pw / 2, oy + ph / 2, 9.15 * m, 0, Math.PI * 2);
  ctx.stroke();
  for (const top of [true, false]) {
    const [x0, y0] = P(top ? 105 : 0, 13.84);
    const [x1] = P(0, 54.16);
    const bh = 16.5 * (ph / 105);
    ctx.strokeRect(x0, top ? oy : oy + ph - bh, x1 - x0, bh);
    void y0;
  }
  ctx.font = `500 11px ${c.font}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';

  const dot = (x: number, y: number, r: number, fill: string | null, stroke: string | null, label?: string) => {
    const [px, py] = P(x, y);
    ctx.beginPath();
    ctx.arc(px, py, r, 0, Math.PI * 2);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }
    if (label) {
      ctx.fillStyle = fill ? '#0b1510' : c.text;
      ctx.fillText(label, px, py + 0.5);
    }
  };
  const arrow = (x0: number, y0: number, x1: number, y1: number, col: string, width: number, dash: number[] = []) => {
    const [a, b] = P(x0, y0);
    const [cx, cy] = P(x1, y1);
    ctx.strokeStyle = col;
    ctx.fillStyle = col;
    ctx.lineWidth = width;
    ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(a, b);
    ctx.lineTo(cx, cy);
    ctx.stroke();
    ctx.setLineDash([]);
    const ang = Math.atan2(cy - b, cx - a);
    const hl = 6 + width;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx - hl * Math.cos(ang - 0.5), cy - hl * Math.sin(ang - 0.5));
    ctx.lineTo(cx - hl * Math.cos(ang + 0.5), cy - hl * Math.sin(ang + 0.5));
    ctx.closePath();
    ctx.fill();
  };

  const d = ins.diagram_data ?? {};
  if (ins.id === 'structure') {
    for (const p of d.defense ?? []) dot(p.x, p.y, 6.5, null, c.team);
    for (const p of d.attack ?? []) dot(p.x, p.y, 6.5, c.team, null);
    ctx.textAlign = 'left';
    ctx.fillStyle = c.text;
    ctx.fillText('● 공격  ○ 수비', ox + 6, oy + ph - 10);
  } else if (ins.id === 'entries') {
    // final third line
    const [lx0, ly] = P(70, 0);
    const [lx1] = P(70, 68);
    ctx.strokeStyle = c.line;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(lx0, ly);
    ctx.lineTo(lx1, ly);
    ctx.stroke();
    ctx.setLineDash([]);
    for (const e of (d.entries ?? []).slice(-12)) arrow(e.x0, e.y0, e.x1, e.y1, c.team, 1.2, [3, 3]);
    const total = (d.lanes?.left ?? 0) + (d.lanes?.center ?? 0) + (d.lanes?.right ?? 0);
    const laneY = { left: 68 / 6, center: 34, right: (5 * 68) / 6 } as const;
    for (const lane of ['left', 'center', 'right'] as const) {
      const n = d.lanes?.[lane] ?? 0;
      const share = total ? n / total : 0;
      if (n) arrow(58, laneY[lane], 86, laneY[lane], c.accent, 2 + 8 * share);
      const [tx, ty] = P(93, laneY[lane]);
      ctx.fillStyle = c.text;
      ctx.font = `500 12px ${c.font}`;
      ctx.textAlign = 'center';
      ctx.fillText(`${Math.round(share * 100)}%`, tx, ty);
    }
  } else if (ins.id === 'hubs') {
    const nodes: any[] = d.nodes ?? [];
    const byKey = new Map(nodes.map((n) => [n.key, n]));
    const maxE = Math.max(1, ...(d.edges ?? []).map((e: any) => e.n));
    for (const e of d.edges ?? []) {
      const a = byKey.get(e.from);
      const b = byKey.get(e.to);
      if (!a || !b) continue;
      const [x0, y0] = P(a.x, a.y);
      const [x1, y1] = P(b.x, b.y);
      ctx.strokeStyle = c.team;
      ctx.globalAlpha = 0.35 + 0.5 * (e.n / maxE);
      ctx.lineWidth = 1 + 4 * (e.n / maxE);
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    const maxN = Math.max(1, ...nodes.map((n) => n.n));
    for (const n of nodes) dot(n.x, n.y, 6 + 6 * (n.n / maxN), c.team, null, n.label);
  } else if (ins.id === 'transitions') {
    for (const [z, x0, x1] of [
      ['low', 0, 35],
      ['mid', 35, 70],
      ['high', 70, 105],
    ] as const) {
      const [, ya] = P(x1, 0);
      const [, yb] = P(x0, 0);
      if (z !== 'low') {
        ctx.strokeStyle = c.line;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(ox, yb);
        ctx.lineTo(ox + pw, yb);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.fillStyle = c.text;
      ctx.textAlign = 'right';
      ctx.font = `500 11px ${c.font}`;
      ctx.fillText(`탈취 ${d.wonZ?.[z] ?? 0} · 상실 ${d.lostZ?.[z] ?? 0}`, ox + pw - 6, ya + 12);
    }
    for (const e of d.won ?? []) dot(e.x, e.y, 6, c.accent, null);
    for (const e of d.lost ?? []) {
      const [px, py] = P(e.x, e.y);
      ctx.strokeStyle = c.danger;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(px - 5, py - 5);
      ctx.lineTo(px + 5, py + 5);
      ctx.moveTo(px + 5, py - 5);
      ctx.lineTo(px - 5, py + 5);
      ctx.stroke();
    }
  }
  ctx.restore();
}
