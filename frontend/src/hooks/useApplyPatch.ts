import { useState } from 'react';
import { api } from '../api/client';
import { useProjectStore } from '../store/projectStore';

/** Apply a project_state patch and recompute metrics, on the analysis server when there is a job, else in the browser. */
export function useApplyPatch() {
  const [saving, setSaving] = useState(false);
  const apply = async (patch: Record<string, any>) => {
    const { projectState, backendUrl, jobId, setProjectState, setMetrics, recalculateLocal } = useProjectStore.getState();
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
  return { apply, saving };
}

/** Flip which way our team attacks in the video (used when the automatic guess is wrong). */
export function flippedPeriods(projectState: any) {
  const periods = projectState?.periods?.length ? projectState.periods : [{ period: 1, start_sec: 0, end_sec: 30, home_attack_direction: 'ltr' }];
  return periods.map((p: any) => ({ ...p, home_attack_direction: (p.home_attack_direction ?? 'ltr') === 'ltr' ? 'rtl' : 'ltr' }));
}
