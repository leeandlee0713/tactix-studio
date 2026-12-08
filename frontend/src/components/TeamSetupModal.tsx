import { X } from 'lucide-react';
import React, { useState } from 'react';
import { api } from '../api/client';
import { useProjectStore } from '../store/projectStore';

/**
 * "Which of the two recognised shirt colours is our team?" The chosen colour becomes home (우리팀):
 * the board draws it attacking upwards and the analysis is written from its point of view.
 */
export const TeamSetupModal: React.FC = () => {
  const { teamPrompt, setTeamPrompt, jobId, projectState, setProjectState, setMetrics, swapTeamsLocal } = useProjectStore();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!teamPrompt) return null;

  const currentHomeKey = projectState?.team_setup?.home_key ?? 'team_a';

  const choose = async (key: string) => {
    setBusy(true);
    setErr(null);
    try {
      if (teamPrompt.source === 'server' && jobId) {
        const res = await api.setTeamSetup(jobId, key);
        if (res.metrics) setMetrics(res.metrics);
        const st = useProjectStore.getState().projectState;
        if (st) setProjectState({ ...st, team_setup: { ...(st.team_setup ?? {}), home_key: key, confirmed: true } });
        // tracks were relabelled on the server
        const tr = await api.getTracks(jobId);
        useProjectStore.setState({ tracks: tr.tracks });
      } else {
        if (key !== currentHomeKey) swapTeamsLocal();
        const st = useProjectStore.getState().projectState;
        if (st) setProjectState({ ...st, team_setup: { ...(st.team_setup ?? {}), confirmed: true } });
      }
      setTeamPrompt(null);
    } catch (e: any) {
      setErr(`저장하지 못했어요 (${e.message})`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true" aria-label="우리팀 고르기">
      <div className="flex w-full max-w-md flex-col gap-5 rounded-2xl border border-line bg-card p-6">
        <div className="flex items-start justify-between gap-4">
          <h2 className="text-[15px] font-medium leading-snug text-ink">컴퓨터가 인식한 두 팀 색상 중 어느 팀을 &lsquo;우리팀&rsquo;으로 설정할까요?</h2>
          <button type="button" onClick={() => setTeamPrompt(null)} className="icon-btn" aria-label="나중에 고르기">
            <X size={18} strokeWidth={1.5} />
          </button>
        </div>
        <div className="grid grid-cols-2 gap-3">
          {teamPrompt.teams.map((tm, i) => (
            <button
              key={tm.key}
              type="button"
              disabled={busy}
              onClick={() => choose(tm.key)}
              className="flex flex-col items-start gap-3 rounded-xl border border-line bg-sunk p-4 text-left transition-colors hover:border-[rgba(237,237,237,0.24)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
            >
              <span className="h-12 w-full rounded-lg border border-line" style={{ background: tm.hex }} />
              {tm.thumbs && tm.thumbs.length > 0 && (
                <span className="flex gap-1">
                  {tm.thumbs.slice(0, 4).map((src, k) => (
                    <img key={k} src={src.startsWith('data:') ? src : `data:image/jpeg;base64,${src}`} alt="" className="h-10 w-8 rounded object-cover" />
                  ))}
                </span>
              )}
              <span className="text-[13px] text-ink">색상 {i + 1}</span>
              <span className="font-mono text-[12px] uppercase text-muted">
                {tm.hex}
                {tm.share != null ? ` · 인식 ${Math.round(tm.share * 100)}%` : ''}
              </span>
            </button>
          ))}
        </div>
        <p className="text-[12px] leading-relaxed text-muted">
          고른 팀이 작전판에서 항상 아래에서 위로 공격하고, 분석도 그 팀 기준으로 써요. 심판 색은 자동으로 뺐어요.
        </p>
        {err && <p className="text-[13px] text-danger">{err}</p>}
      </div>
    </div>
  );
};
