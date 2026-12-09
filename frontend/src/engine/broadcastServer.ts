/** Broadcast chunks from an analysis-server job. A chunk still being analysed is waited for (HTTP 425). */
import { api } from '../api/client';
import type { BroadcastChunk, BroadcastMeta, BroadcastSource } from './broadcastTypes';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function serverBroadcastSource(jobId: string, opts: { pollMs?: number; maxWaitMs?: number } = {}): BroadcastSource {
  const pollMs = opts.pollMs ?? 3000;
  const maxWait = opts.maxWaitMs ?? 30 * 60 * 1000;
  return {
    kind: 'server',
    getMeta: async () => (await api.broadcastMeta(jobId)) as BroadcastMeta,
    getChunk: async (idx, wait = true) => {
      const t0 = Date.now();
      for (;;) {
        const c = await api.broadcastChunk(jobId, idx);
        if (c) return c as BroadcastChunk;
        if (!wait) return null;
        if (Date.now() - t0 > maxWait) throw new Error(`${idx + 1}번째 구간이 아직 분석 중이에요`);
        await sleep(pollMs);
      }
    },
  };
}
