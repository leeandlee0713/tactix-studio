import React from 'react';
import { useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';
import { PositionBadge } from './PositionBadge';
import { hms, loadEstimate, observationCount, tacticalFrameAt, holdTime } from '../engine/broadcastPlayback';

/** "관측 18/22명 · 추론 4명 포함" for the moment on the board (own subscription: re-renders with the clock). */
const ObservationBadge: React.FC = () => {
  const broadcast = useProjectStore((s) => s.broadcast);
  const t = useProjectStore((s) => s.currentTime);
  if (!broadcast) return null;
  const f = tacticalFrameAt(broadcast.chunks[broadcast.active], holdTime(broadcast.meta, t).t);
  const c = observationCount(f);
  return (
    <span
      data-testid="obs-badge"
      className="rounded-md border border-line px-2 py-0.5 text-[12px] text-ink-2 tabular-nums"
      title="카메라에 보인 선수(관측)와 포메이션·공 위치로 화면 밖 위치를 추정한 선수(추론)"
    >
      관측 {c.observed}/{c.total || 22}명 · 추론 {c.inferred}명 포함
    </span>
  );
};

const fmtM = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(1)}m`);
const fmtS = (v: number | null | undefined) => (v == null ? '–' : `${v.toFixed(1)}초`);

/** "home#101" -> "인식 101" ; keeps real names as they are */
export function friendlyPlayerKey(key?: string | null): string {
  if (!key) return '';
  const m = /^(home|away)#(\d+)$/.exec(key);
  return m ? `인식 번호 ${m[2]}` : key;
}

export const MetricsPanel: React.FC = () => {
  const { metrics, selectedTeam, analysisSummary, broadcast, tracks, showBroadcastLoad, setBroadcastFlag } = useProjectStore();

  if (!metrics) {
    return (
      <section className="panel px-4 py-6 text-[13px] text-ink-2">영상을 올리거나 예시 경기를 불러오면 지표가 나와요</section>
    );
  }

  const team = metrics.teams?.[selectedTeam];
  const teamName = selectedTeam === 'home' ? '우리팀' : '상대팀';
  const poss = metrics.possession;
  const parts = [
    { key: 'home', label: '우리팀', sec: poss.home_sec ?? 0, color: tokens.home },
    { key: 'contested', label: '볼 경합', sec: poss.contested_sec ?? 0, color: '#6b6b70' },
    { key: 'loose', label: '루즈볼(소유권 없음)', sec: poss.loose_sec ?? 0, color: '#3a3a3e' },
    { key: 'away', label: '상대팀', sec: poss.away_sec ?? 0, color: tokens.away },
  ];
  const totalPoss = Math.max(0.01, parts.reduce((a, p) => a + p.sec, 0) + (poss.dead_sec ?? 0));
  const spIn = team?.spacing?.in_possession ?? {};
  const spOut = team?.spacing?.out_of_possession ?? {};
  const thirds = team?.ball_zone_time?.in_possession?.thirds;
  const formIn = team?.formation?.in_possession?.string ?? team?.formation?.overall?.string ?? '–';
  const formOut = team?.formation?.out_of_possession?.string ?? team?.formation?.overall?.string ?? '–';

  const stats = [
    { label: '공격할 때 포메이션', value: formIn },
    { label: '수비할 때 포메이션', value: formOut },
    {
      label: '공격할 때 팀 폭 × 길이',
      value: spIn.team_width_m != null ? `${spIn.team_width_m.toFixed(0)} × ${spIn.team_length_m?.toFixed(0) ?? '–'}m` : '–',
    },
    { label: '수비 라인 높이 (수비할 때)', value: fmtM(spOut.defensive_line_height_m) },
  ];

  const spacingRows: Array<{ label: string; hint: string; inV: string; outV: string }> = [
    { label: '팀 폭', hint: '가장 왼쪽 선수와 오른쪽 선수 사이', inV: fmtM(spIn.team_width_m), outV: fmtM(spOut.team_width_m) },
    { label: '팀 길이', hint: '가장 뒤 선수와 앞 선수 사이', inV: fmtM(spIn.team_length_m), outV: fmtM(spOut.team_length_m) },
    { label: '수비 라인 높이', hint: '자기 골라인에서 수비 라인까지', inV: fmtM(spIn.defensive_line_height_m), outV: fmtM(spOut.defensive_line_height_m) },
    { label: '수비–미드필드 간격', hint: '1선과 2선 사이 거리', inV: fmtM(spIn.line_1_to_2_gap_m), outV: fmtM(spOut.line_1_to_2_gap_m) },
    { label: '미드필드–공격 간격', hint: '2선과 3선 사이 거리', inV: fmtM(spIn.line_2_to_3_gap_m), outV: fmtM(spOut.line_2_to_3_gap_m) },
    { label: '선수 사이 가로 간격', hint: '옆 선수까지 평균 거리', inV: fmtM(spIn.horizontal_spacing_m), outV: fmtM(spOut.horizontal_spacing_m) },
    { label: '선수 사이 세로 간격', hint: '앞뒤 선수까지 평균 거리', inV: fmtM(spIn.vertical_spacing_m), outV: fmtM(spOut.vertical_spacing_m) },
  ];

  const bw = metrics.broadcast_window as { t_start: number; t_end: number } | undefined;
  const load = broadcast && showBroadcastLoad && bw ? loadEstimate(tracks.filter((r) => r.t >= bw.t_start && r.t < bw.t_end), selectedTeam) : null;
  const validPct = Math.round((metrics.quality?.valid_frame_ratio ?? 0) * 100);
  const visible = team?.coverage?.mean_visible_field_players;

  return (
    <section className="panel flex flex-col gap-6 p-4">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="panel-title">
          {teamName} 지표 <span className="ml-1 text-[13px] font-normal text-ink-2">작전판에서 팀을 바꿀 수 있어요</span>
        </h2>
        {broadcast && (
          <div className="flex w-full flex-wrap items-center gap-2 text-[12px] text-muted tabular-nums" data-testid="broadcast-metrics-note">
            <ObservationBadge />
            {bw && (
              <span>
                지금 구간 {hms(bw.t_start)}–{hms(bw.t_end)} 기준 · 화면 밖 선수는 추론 위치 포함
              </span>
            )}
          </div>
        )}
        <span className="text-[12px] text-muted tabular-nums">
          영상 인식률 {validPct}% · 화면 내 평균 인식 선수 {visible != null ? visible.toFixed(1) : '–'}명
          {analysisSummary ? ` · 경기장 선 기준 맞춤 ${Math.round(analysisSummary.touchlineRatio * 100)}%` : ''}
        </span>
      </header>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map((s) => (
          <div key={s.label} className="flex flex-col gap-3 rounded-xl border border-line bg-sunk p-4">
            <span className="label">{s.label}</span>
            <span className="stat">{s.value}</span>
          </div>
        ))}
      </div>

      {broadcast && (
        <div className="flex flex-col gap-2" data-testid="broadcast-load">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-[13px] font-medium text-ink" title="중계화면 추정치(참고용)">
              이동 거리 · 스프린트 <span className="ml-1 text-[12px] font-normal text-muted">중계화면 추정치(참고용)</span>
            </h3>
            <button type="button" className="chip" aria-pressed={showBroadcastLoad} onClick={() => setBroadcastFlag('showBroadcastLoad', !showBroadcastLoad)}>
              {showBroadcastLoad ? '추정치 숨기기' : '추정치 보기'}
            </button>
          </div>
          {load ? (
            <p className="text-[13px] text-ink-2 tabular-nums" title="중계화면 추정치(참고용)">
              화면에 보인 {Math.round(load.observedSec / 60)}선수·분 동안 {load.distanceKm.toFixed(2)}km, 스프린트(초속 7m 이상 1초) {load.sprints}회.
              카메라가 비추지 않은 시간과 추론 위치는 빼고 셌어요.
            </p>
          ) : (
            <p className="text-[12px] text-muted">중계화면은 선수가 자주 화면 밖으로 나가서 거리와 속도가 실제와 다를 수 있어요. 기본으로 꺼 두었어요.</p>
          )}
        </div>
      )}

      <div className="flex flex-col gap-3">
        <div className="flex items-baseline justify-between">
          <h3 className="text-[13px] font-medium text-ink">공 소유 시간</h3>
          <span className="text-[12px] text-muted tabular-nums">
            볼 경합 {fmtS(poss.contested_sec ?? 0)} · 루즈볼(소유권 없음) {fmtS(poss.loose_sec ?? 0)} · 전체 {fmtS(totalPoss)}
          </span>
        </div>
        <div className="flex h-3 overflow-hidden rounded-full bg-sunk" role="img" aria-label="공 소유 시간 비율">
          {parts.map((p) => (
            <div key={p.key} style={{ width: `${(p.sec / totalPoss) * 100}%`, background: p.color }} />
          ))}
        </div>
        <ul className="flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-ink-2 tabular-nums">
          {parts.map((p) => (
            <li key={p.key} className="flex items-center gap-2">
              <span className="team-dot" style={{ background: p.color }} />
              {p.label} {fmtS(p.sec)} <span className="text-muted">{Math.round((p.sec / totalPoss) * 100)}%</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="flex flex-col gap-2 lg:col-span-3">
          <h3 className="text-[13px] font-medium text-ink">선수 간격</h3>
          <table className="w-full text-[13px] tabular-nums">
            <thead>
              <tr className="text-left text-[12px] text-muted">
                <th className="py-2 font-normal" />
                <th className="py-2 text-right font-normal">공격할 때</th>
                <th className="py-2 text-right font-normal">수비할 때</th>
              </tr>
            </thead>
            <tbody>
              {spacingRows.map((r) => (
                <tr key={r.label} className="border-t border-line">
                  <td className="py-2 text-ink-2" title={r.hint}>
                    {r.label}
                  </td>
                  <td className="py-2 text-right text-ink">{r.inV}</td>
                  <td className="py-2 text-right text-ink">{r.outV}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-col gap-3 lg:col-span-2">
          <h3 className="text-[13px] font-medium text-ink">공격 시 지역별 점유율 (3등분)</h3>
          {thirds ? <ThirdsPitch thirds={thirds} /> : <p className="text-[12px] text-muted">공을 찾은 장면이 적어 계산하지 못했어요</p>}
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <h3 className="text-[13px] font-medium text-ink">포지션별 평균 위치</h3>
        <p className="text-[12px] text-muted">약어를 누르면 한국어 이름과 비율이 나와요</p>
        <div className="flex flex-wrap gap-1.5">
          {(team?.roles ?? []).map((r: any) => (
            <div key={r.slot} className="inline-flex h-8 items-center gap-2 rounded-lg border border-line pl-1 pr-3 text-[12px]">
              <PositionBadge position={r.position} />
              <span className="text-ink-2">{r.occupants?.[0]?.name || friendlyPlayerKey(r.occupants?.[0]?.player_key) || "–"}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};

/** Mini pitch split into thirds (own third on the left, attack to the right), shaded by the share of time. */
export const ThirdsPitch: React.FC<{ thirds: any }> = ({ thirds }) => {
  const zones = [
    { k: 'defensive', label: '수비 3분의 1' },
    { k: 'middle', label: '중앙 3분의 1' },
    { k: 'attacking', label: '공격 3분의 1' },
  ];
  const W = 315;
  const H = 204;
  const max = Math.max(1, ...zones.map((z) => Number(thirds?.[z.k]?.pct ?? 0)));
  return (
    <figure className="flex flex-col gap-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="공격 시 지역별 점유율">
        <rect x={0} y={0} width={W} height={H} rx={8} fill={tokens.board.grass} />
        {zones.map((z, i) => {
          const pct = Number(thirds?.[z.k]?.pct ?? 0);
          return (
            <g key={z.k}>
              <rect x={(i * W) / 3} y={0} width={W / 3} height={H} fill={tokens.accent} opacity={0.08 + 0.5 * (pct / max)} />
              <text x={(i * W) / 3 + W / 6} y={H / 2 + 2} textAnchor="middle" fill="#ffffff" fontSize={22} fontWeight={500} style={{ fontVariantNumeric: 'tabular-nums' }}>
                {pct.toFixed(0)}%
              </text>
              <text x={(i * W) / 3 + W / 6} y={H / 2 + 24} textAnchor="middle" fill="rgba(255,255,255,0.7)" fontSize={11}>
                {z.label}
              </text>
            </g>
          );
        })}
        <g fill="none" stroke="rgba(255,255,255,0.7)" strokeWidth={1.2}>
          <rect x={1} y={1} width={W - 2} height={H - 2} rx={7} />
          <line x1={W / 2} y1={1} x2={W / 2} y2={H - 1} />
          <circle cx={W / 2} cy={H / 2} r={27} />
          <rect x={1} y={H / 2 - 60} width={49} height={120} />
          <rect x={W - 50} y={H / 2 - 60} width={49} height={120} />
          <line x1={W / 3} y1={1} x2={W / 3} y2={H - 1} strokeDasharray="4 4" opacity={0.6} />
          <line x1={(2 * W) / 3} y1={1} x2={(2 * W) / 3} y2={H - 1} strokeDasharray="4 4" opacity={0.6} />
        </g>
      </svg>
      <figcaption className="text-[12px] text-muted">왼쪽 우리 골대 → 오른쪽 상대 골대</figcaption>
    </figure>
  );
};
