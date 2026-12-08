import { ArrowLeftRight } from 'lucide-react';
import React, { useState } from 'react';
import { api } from '../api/client';
import { POSITIONS } from '../data/positions';
import { useProjectStore } from '../store/projectStore';
import { PositionBadge } from './PositionBadge';

export const RosterEditor: React.FC = () => {
  const { jobId, backendUrl, metrics, projectState, selectedTeam, recalculateLocal, setMetrics, setProjectState } =
    useProjectStore();
  const [mergeInto, setMergeInto] = useState('');
  const [mergeFrom, setMergeFrom] = useState('');
  const [saving, setSaving] = useState(false);

  const teamPlayers = metrics?.teams?.[selectedTeam]?.player_avg_positions ?? [];
  const roster: any[] = projectState?.roster ?? [];
  const posKeys = Object.keys(POSITIONS);
  const dir = projectState?.periods?.[0]?.home_attack_direction ?? 'ltr';

  const applyPatch = async (patch: Record<string, any>) => {
    if (!projectState) return;
    setSaving(true);
    try {
      if (backendUrl && jobId) {
        setProjectState({ ...projectState, ...patch });
        const res = await api.recalculate(jobId, patch);
        setMetrics(res.metrics);
      } else {
        recalculateLocal(patch);
      }
    } finally {
      setSaving(false);
    }
  };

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

  const handleMerge = async () => {
    if (!projectState) return;
    const intoId = Number(mergeInto);
    const fromIds = mergeFrom
      .split(',')
      .map((s) => Number(s.trim()))
      .filter((n) => !Number.isNaN(n) && n > 0);
    if (Number.isNaN(intoId) || !fromIds.length) return;
    const nextMerges = [...(projectState.id_merges ?? []), { into: intoId, from: fromIds, t: 0 }];
    await applyPatch({ id_merges: nextMerges });
    setMergeInto('');
    setMergeFrom('');
  };

  const toggleAttackDirection = async () => {
    if (!projectState) return;
    const next = dir === 'ltr' ? 'rtl' : 'ltr';
    const nextPeriods = (
      projectState.periods ?? [{ period: 1, start_sec: 0, end_sec: 30, home_attack_direction: next }]
    ).map((p: any, i: number) => (i === 0 ? { ...p, home_attack_direction: next } : p));
    await applyPatch({ periods: nextPeriods });
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-[13px] text-ink-2">
          홈 공격 방향: 영상 기준 <span className="text-ink">{dir === 'ltr' ? '왼쪽 → 오른쪽' : '오른쪽 → 왼쪽'}</span>
        </span>
        <button type="button" onClick={toggleAttackDirection} disabled={!projectState || saving} className="btn-secondary btn-sm">
          <ArrowLeftRight size={16} strokeWidth={1.5} />
          방향 바꾸기
        </button>
      </div>

      <div className="flex flex-col gap-2 rounded-xl border border-line bg-sunk p-3">
        <div className="text-[13px] text-ink">같은 선수 합치기</div>
        <p className="text-[12px] text-muted">
          선수가 가려지거나 화면 밖으로 나갔다 오면 다른 추적 번호가 붙을 수 있어요. 같은 사람이면 번호를 합쳐 주세요.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <input value={mergeInto} onChange={(e) => setMergeInto(e.target.value)} placeholder="남길 번호 (예: 12)" className="field w-36" inputMode="numeric" />
          <span className="text-muted">←</span>
          <input value={mergeFrom} onChange={(e) => setMergeFrom(e.target.value)} placeholder="합칠 번호 (예: 31, 47)" className="field w-44" />
          <button type="button" onClick={handleMerge} disabled={!projectState || saving || !mergeInto || !mergeFrom} className="btn-secondary">
            합치기
          </button>
          {saving && <span className="text-[12px] text-ink-2">다시 계산하는 중</span>}
        </div>
      </div>

      <div className="max-h-80 overflow-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-left text-[13px]">
          <thead className="sticky top-0 bg-card">
            <tr className="text-[12px] text-muted">
              <th className="px-3 py-2 font-normal">추적 번호</th>
              <th className="px-3 py-2 font-normal">등번호</th>
              <th className="px-3 py-2 font-normal">이름</th>
              <th className="px-3 py-2 font-normal">자동 포지션</th>
              <th className="px-3 py-2 font-normal">직접 지정</th>
            </tr>
          </thead>
          <tbody>
            {teamPlayers.length === 0 && (
              <tr>
                <td colSpan={5} className="px-3 py-4 text-muted">
                  아직 선수가 없어요
                </td>
              </tr>
            )}
            {teamPlayers.map((p: any) => {
              const rEntry = roster.find((r) => r.player_key === p.player_key);
              return (
                <tr key={p.player_key} className="border-t border-line hover:bg-raised/40">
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
                      aria-label="포지션 직접 지정"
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
