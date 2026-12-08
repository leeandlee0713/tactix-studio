import React, { useState } from 'react';
import { api } from '../api/client';
import { POSITIONS } from '../data/positions';
import { useProjectStore } from '../store/projectStore';
import { PositionBadge } from './PositionBadge';

export const RosterEditor: React.FC = () => {
  const { jobId, metrics, projectState, selectedTeam, setMetrics, setProjectState } = useProjectStore();
  const [mergeInto, setMergeInto] = useState('');
  const [mergeFrom, setMergeFrom] = useState('');
  const [saving, setSaving] = useState(false);

  const teamPlayers = metrics?.teams?.[selectedTeam]?.player_avg_positions ?? [];
  const roster: any[] = projectState?.roster ?? [];
  const posKeys = Object.keys(POSITIONS);

  const handleRosterChange = async (playerKey: string, patch: { number?: number | null; name?: string; position_override?: string | null }) => {
    if (!projectState || !jobId) return;
    const nextRoster = [...roster];
    const idx = nextRoster.findIndex((r) => r.player_key === playerKey);
    const pInfo = teamPlayers.find((p: any) => p.player_key === playerKey);
    if (idx >= 0) {
      nextRoster[idx] = { ...nextRoster[idx], ...patch, number_source: patch.number !== undefined ? 'user' : nextRoster[idx].number_source };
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
    setSaving(true);
    try {
      const updatedState = { ...projectState, roster: nextRoster };
      setProjectState(updatedState);
      const res = await api.recalculate(jobId, { roster: nextRoster });
      setMetrics(res.metrics);
    } finally {
      setSaving(false);
    }
  };

  const handleMerge = async () => {
    if (!jobId || !projectState) return;
    const intoId = Number(mergeInto);
    const fromIds = mergeFrom
      .split(',')
      .map((s) => Number(s.trim()))
      .filter((n) => !Number.isNaN(n) && n > 0);
    if (Number.isNaN(intoId) || !fromIds.length) return;
    const nextMerges = [...(projectState.id_merges ?? []), { into: intoId, from: fromIds, t: 0 }];
    setSaving(true);
    try {
      setProjectState({ ...projectState, id_merges: nextMerges });
      const res = await api.recalculate(jobId, { id_merges: nextMerges });
      setMetrics(res.metrics);
      setMergeInto('');
      setMergeFrom('');
    } finally {
      setSaving(false);
    }
  };

  const toggleAttackDirection = async () => {
    if (!jobId || !projectState) return;
    const cur = projectState.periods?.[0]?.home_attack_direction ?? 'ltr';
    const next = cur === 'ltr' ? 'rtl' : 'ltr';
    const nextPeriods = (projectState.periods ?? [{ period: 1, start_sec: 0, end_sec: 30, home_attack_direction: next }]).map(
      (p: any, i: number) => (i === 0 ? { ...p, home_attack_direction: next } : p),
    );
    setSaving(true);
    try {
      setProjectState({ ...projectState, periods: nextPeriods });
      const res = await api.recalculate(jobId, { periods: nextPeriods });
      setMetrics(res.metrics);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 text-xs flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-[#f3f6fb]">로스터 &amp; 트랙 ID 병합 ({selectedTeam.toUpperCase()})</h3>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleAttackDirection}
            disabled={!jobId || saving}
            className="px-2.5 py-1 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#62d6a8] hover:border-[#62d6a8]"
          >
            공격 방향 전환 ({projectState?.periods?.[0]?.home_attack_direction ?? 'ltr'})
          </button>
          {saving && <span className="text-[#22e1ff]">재계산 중...</span>}
        </div>
      </div>

      {/* Track ID Merge */}
      <div className="flex flex-wrap items-center gap-2 bg-[#0e1626] border border-[#1b2740] rounded-xl p-2.5">
        <span className="text-[#8f9bb3]">ID 병합:</span>
        <input
          value={mergeInto}
          onChange={(e) => setMergeInto(e.target.value)}
          placeholder="기준 ID (예: 101)"
          className="w-28 px-2 py-1 rounded bg-[#0a101c] border border-[#1b2740]"
        />
        <span className="text-[#8f9bb3]">←</span>
        <input
          value={mergeFrom}
          onChange={(e) => setMergeFrom(e.target.value)}
          placeholder="병합할 ID들 (쉼표 구분)"
          className="w-40 px-2 py-1 rounded bg-[#0a101c] border border-[#1b2740]"
        />
        <button
          type="button"
          onClick={handleMerge}
          disabled={!jobId || saving}
          className="px-3 py-1 rounded bg-[#22e1ff] text-[#062230] font-semibold disabled:opacity-40"
        >
          병합 + 재계산
        </button>
      </div>

      {/* Player Table */}
      <div className="overflow-x-auto max-h-64 overflow-y-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="text-[#8f9bb3] border-b border-[#1b2740]">
              <th className="py-1.5 pr-2">트랙</th>
              <th className="py-1.5 pr-2">등번호</th>
              <th className="py-1.5 pr-2">이름</th>
              <th className="py-1.5 pr-2">자동 포지션</th>
              <th className="py-1.5">수동 덮어쓰기</th>
            </tr>
          </thead>
          <tbody>
            {teamPlayers.map((p: any) => {
              const rEntry = roster.find((r) => r.player_key === p.player_key);
              return (
                <tr key={p.player_key} className="border-b border-[#1b2740]/50">
                  <td className="py-1.5 pr-2 font-mono text-[#8f9bb3]">{p.track_ids?.join(',')}</td>
                  <td className="py-1.5 pr-2">
                    <input
                      type="number"
                      min={0}
                      max={99}
                      defaultValue={p.jersey_num ?? ''}
                      onBlur={(e) => {
                        const v = e.target.value ? Number(e.target.value) : null;
                        if (v !== p.jersey_num) handleRosterChange(p.player_key, { number: v });
                      }}
                      className="w-14 px-1.5 py-0.5 rounded bg-[#0e1626] border border-[#1b2740]"
                    />
                  </td>
                  <td className="py-1.5 pr-2">
                    <input
                      defaultValue={p.name ?? ''}
                      placeholder="이름"
                      onBlur={(e) => {
                        if (e.target.value !== (p.name ?? '')) handleRosterChange(p.player_key, { name: e.target.value });
                      }}
                      className="w-24 px-1.5 py-0.5 rounded bg-[#0e1626] border border-[#1b2740]"
                    />
                  </td>
                  <td className="py-1.5 pr-2">
                    <PositionBadge position={p.primary_position} shares={p.position_shares} />
                    {p.free_role && <span className="ml-1 text-[10px] text-[#ff5d8f]">프리롤</span>}
                  </td>
                  <td className="py-1.5">
                    <select
                      value={rEntry?.position_override ?? ''}
                      onChange={(e) => handleRosterChange(p.player_key, { position_override: e.target.value || null })}
                      className="px-1.5 py-0.5 rounded bg-[#0e1626] border border-[#1b2740] text-[#f3f6fb]"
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
