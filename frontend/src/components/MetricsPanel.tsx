import React from 'react';
import { useProjectStore } from '../store/projectStore';
import { PositionBadge } from './PositionBadge';

export const MetricsPanel: React.FC = () => {
  const { metrics, selectedTeam } = useProjectStore();

  if (!metrics) {
    return (
      <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 text-xs text-[#8f9bb3]">
        영상을 업로드하거나 데모를 불러오면 전술 지표가 표시됩니다.
      </div>
    );
  }

  const team = metrics.teams?.[selectedTeam];
  const poss = metrics.possession;
  const totalPoss = Math.max(
    0.01,
    (poss.home_sec ?? 0) + (poss.away_sec ?? 0) + (poss.contested_sec ?? 0) + (poss.loose_sec ?? 0) + (poss.dead_sec ?? 0),
  );
  const spIn = team?.spacing?.in_possession ?? {};
  const spOut = team?.spacing?.out_of_possession ?? {};
  const bztIn = team?.ball_zone_time?.in_possession;

  return (
    <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-bold text-[#f3f6fb]">전술 지표 ({selectedTeam.toUpperCase()})</h3>
        <span className="text-[11px] text-[#8f9bb3]">
          유효 프레임 {(metrics.quality.valid_frame_ratio * 100).toFixed(0)}% · 평균 가시 선수 {team?.coverage?.mean_visible_field_players?.toFixed(1)}명
        </span>
      </div>

      {/* Possession bar */}
      <div>
        <div className="flex justify-between text-xs mb-1">
          <span className="text-[#22e1ff]">HOME {poss.home_sec.toFixed(1)}s</span>
          <span className="text-[#8f9bb3]">경합 {poss.contested_sec.toFixed(1)}s · 루즈 {poss.loose_sec.toFixed(1)}s</span>
          <span className="text-[#ff5d8f]">AWAY {poss.away_sec.toFixed(1)}s</span>
        </div>
        <div className="h-2 rounded-full overflow-hidden bg-[#0e1626] flex">
          <div style={{ width: `${(poss.home_sec / totalPoss) * 100}%` }} className="bg-[#22e1ff]" />
          <div style={{ width: `${(poss.contested_sec / totalPoss) * 100}%` }} className="bg-[#62d6a8]" />
          <div style={{ width: `${(poss.loose_sec / totalPoss) * 100}%` }} className="bg-[#8f9bb3]/40" />
          <div style={{ width: `${(poss.away_sec / totalPoss) * 100}%` }} className="bg-[#ff5d8f]" />
        </div>
      </div>

      {/* Formation & Spacing */}
      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="bg-[#0e1626] border border-[#1b2740] rounded-xl p-3">
          <div className="text-[#8f9bb3] mb-1">공격 시 (In Possession)</div>
          <div className="text-lg font-bold text-[#22e1ff]">{team?.formation?.in_possession?.string ?? team?.formation?.overall?.string ?? 'N/A'}</div>
          <div className="mt-2 space-y-0.5 text-[#c5cee0]">
            <div>폭/길이: {spIn.team_width_m != null ? `${spIn.team_width_m.toFixed(1)}m × ${spIn.team_length_m?.toFixed(1)}m` : spIn.reason ?? '표본 부족'}</div>
            <div>수비 라인: {spIn.defensive_line_height_m != null ? `${spIn.defensive_line_height_m.toFixed(1)}m` : '-'}</div>
            <div>1-2 / 2-3선: {spIn.line_1_to_2_gap_m != null ? `${spIn.line_1_to_2_gap_m.toFixed(1)}m / ${spIn.line_2_to_3_gap_m?.toFixed(1) ?? '-'}m` : '-'}</div>
          </div>
        </div>
        <div className="bg-[#0e1626] border border-[#1b2740] rounded-xl p-3">
          <div className="text-[#8f9bb3] mb-1">수비 시 (Out of Possession)</div>
          <div className="text-lg font-bold text-[#ff5d8f]">{team?.formation?.out_of_possession?.string ?? team?.formation?.overall?.string ?? 'N/A'}</div>
          <div className="mt-2 space-y-0.5 text-[#c5cee0]">
            <div>폭/길이: {spOut.team_width_m != null ? `${spOut.team_width_m.toFixed(1)}m × ${spOut.team_length_m?.toFixed(1)}m` : spOut.reason ?? '표본 부족'}</div>
            <div>수비 라인: {spOut.defensive_line_height_m != null ? `${spOut.defensive_line_height_m.toFixed(1)}m` : '-'}</div>
            <div>가로/세로 간격: {spOut.horizontal_spacing_m != null ? `${spOut.horizontal_spacing_m.toFixed(1)}m / ${spOut.vertical_spacing_m?.toFixed(1) ?? '-'}m` : '-'}</div>
          </div>
        </div>
      </div>

      {/* Ball Zone Thirds */}
      {bztIn && (
        <div className="bg-[#0e1626] border border-[#1b2740] rounded-xl p-3 text-xs">
          <div className="text-[#8f9bb3] mb-1.5">공격 시 공 체류 (3서드)</div>
          <div className="grid grid-cols-3 gap-2 text-center">
            <div>
              <div className="text-[#8f9bb3]">수비 지역</div>
              <div className="font-bold text-[#f3f6fb]">{bztIn.thirds?.defensive?.pct?.toFixed(1) ?? 0}%</div>
            </div>
            <div>
              <div className="text-[#8f9bb3]">미드필드</div>
              <div className="font-bold text-[#62d6a8]">{bztIn.thirds?.middle?.pct?.toFixed(1) ?? 0}%</div>
            </div>
            <div>
              <div className="text-[#8f9bb3]">공격 지역</div>
              <div className="font-bold text-[#22e1ff]">{bztIn.thirds?.attacking?.pct?.toFixed(1) ?? 0}%</div>
            </div>
          </div>
        </div>
      )}

      {/* Role slots with clickable PositionBadge (English abbr -> click for Korean) */}
      <div>
        <div className="text-xs text-[#8f9bb3] mb-1.5">역할 슬롯별 평균 포지션 (약어 클릭 시 한국어 표시)</div>
        <div className="flex flex-wrap gap-1.5">
          {(team?.roles ?? []).map((r: any) => (
            <div key={r.slot} className="inline-flex items-center gap-1.5 bg-[#0e1626] border border-[#1b2740] rounded-lg px-2 py-1 text-xs">
              <PositionBadge position={r.position} />
              <span className="text-[#8f9bb3]">{r.occupants?.[0]?.player_key ?? `slot#${r.slot}`}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
