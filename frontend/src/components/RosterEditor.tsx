import { Merge } from 'lucide-react';
import React, { useState } from 'react';
import { POSITIONS } from '../data/positions';
import { useApplyPatch } from '../hooks/useApplyPatch';
import { useProjectStore } from '../store/projectStore';
import { PositionBadge } from './PositionBadge';

export const RosterEditor: React.FC = () => {
  const { metrics, projectState, selectedTeam } = useProjectStore();
  const { apply: applyPatch, saving } = useApplyPatch();
  const [checked, setChecked] = useState<string[]>([]);

  const teamPlayers = metrics?.teams?.[selectedTeam]?.player_avg_positions ?? [];
  const roster: any[] = projectState?.roster ?? [];
  const posKeys = Object.keys(POSITIONS);

  const handleRosterChange = async (
    playerKey: string,
    patch: { number?: number | null; name?: string; position_override?: string | null },
  ) => {
    if (!projectState) return;
    const nextRoster = [...roster];
    const idx = nextRoster.findIndex((r) => r.player_key === playerKey);
    const pInfo = teamPlayers.find((p: any) => p.player_key === playerKey);
    if (idx >= 0) {
      nextRoster[idx] = {
        ...nextRoster[idx],
        ...patch,
        number_source: patch.number !== undefined ? 'user' : nextRoster[idx].number_source,
      };
    } else if (pInfo) {
      nextRoster.push({
        player_key: playerKey,
        track_ids: pInfo.track_ids,
        team: selectedTeam,
        number: patch.number ?? pInfo.jersey_num ?? null,
        number_source: 'user',
        name: patch.name ?? pInfo.name ?? '',
        position_override: patch.position_override ?? null,
      });
    }
    await applyPatch({ roster: nextRoster });
  };

  /** Merge the ticked rows into the one seen the longest (several recognition numbers, one person). */
  const handleMerge = async () => {
    if (!projectState || checked.length < 2) return;
    const rows = teamPlayers.filter((p: any) => checked.includes(p.player_key));
    rows.sort((a: any, b: any) => (b.visible_ratio ?? 0) - (a.visible_ratio ?? 0));
    const intoId = Number(rows[0].track_ids?.[0]);
    const fromIds = rows.slice(1).flatMap((r: any) => (r.track_ids ?? []).map(Number));
    if (!fromIds.length || Number.isNaN(intoId)) return;
    const nextMerges = [...(projectState.id_merges ?? []), { into: intoId, from: fromIds, t: 0 }];
    await applyPatch({ id_merges: nextMerges });
    setChecked([]);
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[46ch] text-[12px] leading-relaxed text-muted">
          선수가 가려졌다 다시 보이면 인식 번호가 새로 붙을 수 있어요. 같은 사람인 줄을 체크하고 합쳐 주세요.
        </p>
        <div className="flex items-center gap-2">
          {saving && <span className="text-[12px] text-ink-2">다시 계산하는 중</span>}
          <button type="button" onClick={handleMerge} disabled={!projectState || saving || checked.length < 2} className="btn-secondary btn-sm">
            <Merge size={16} strokeWidth={1.5} />
            동일 선수 합치기{checked.length >= 2 ? ` (${checked.length})` : ''}
          </button>
        </div>
      </div>

      <div className="max-h-80 overflow-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-left text-[13px]">
          <thead className="sticky top-0 bg-card">
            <tr className="text-[12px] text-muted">
              <th className="w-8 px-3 py-2 font-normal">
                <span className="sr-only">합칠 선수 선택</span>
              </th>
              <th className="px-3 py-2 font-normal">인식 번호</th>
              <th className="px-3 py-2 font-normal">등번호</th>
              <th className="px-3 py-2 font-normal">이름</th>
              <th className="px-3 py-2 font-normal">자동 포지션</th>
              <th className="px-3 py-2 font-normal">포지션 직접 변경</th>
            </tr>
          </thead>
          <tbody>
            {teamPlayers.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-4 text-muted">
                  아직 선수가 없어요
                </td>
              </tr>
            )}
            {teamPlayers.map((p: any) => {
              const rEntry = roster.find((r) => r.player_key === p.player_key);
              return (
                <tr key={p.player_key} className="border-t border-line hover:bg-raised/40">
                  <td className="px-3 py-1.5">
                    <input
                      type="checkbox"
                      checked={checked.includes(p.player_key)}
                      onChange={(e) =>
                        setChecked((c) => (e.target.checked ? [...c, p.player_key] : c.filter((k) => k !== p.player_key)))
                      }
                      className="h-4 w-4 cursor-pointer accent-[#62d6a8]"
                      aria-label={`인식 번호 ${p.track_ids?.join(', ')} 선택`}
                    />
                  </td>
                  <td className="px-3 py-1.5 font-mono text-[12px] tabular-nums text-ink-2">{p.track_ids?.join(', ')}</td>
                  <td className="px-3 py-1.5">
                    <input
                      type="number"
                      min={0}
                      max={99}
                      defaultValue={p.jersey_num ?? ''}
                      onBlur={(e) => {
                        const v = e.target.value ? Number(e.target.value) : null;
                        if (v !== p.jersey_num) handleRosterChange(p.player_key, { number: v });
                      }}
                      className="field h-8 w-16 tabular-nums"
                      aria-label="등번호"
                    />
                  </td>
                  <td className="px-3 py-1.5">
                    <input
                      defaultValue={p.name ?? ''}
                      placeholder="이름"
                      onBlur={(e) => {
                        if (e.target.value !== (p.name ?? '')) handleRosterChange(p.player_key, { name: e.target.value });
                      }}
                      className="field h-8 w-28"
                      aria-label="이름"
                    />
                  </td>
                  <td className="px-3 py-1.5">
                    <PositionBadge position={p.primary_position} shares={p.position_shares} />
                    {p.free_role && <span className="ml-2 text-[12px] text-ink-2">프리롤</span>}
                  </td>
                  <td className="px-3 py-1.5">
                    <select
                      value={rEntry?.position_override ?? ''}
                      onChange={(e) => handleRosterChange(p.player_key, { position_override: e.target.value || null })}
                      className="field h-8"
                      aria-label="포지션 직접 변경"
                    >
                      <option value="">자동</option>
                      {posKeys.map((pk) => (
                        <option key={pk} value={pk}>
                          {pk}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
