import React from 'react';
import { PositionBadge } from '../components/PositionBadge';
import { CHANNEL_KO, CHANNELS, type Layer1Identity, type ReportMeta } from './types';

/** Control <-> Chaos x High <-> Deep plane with the team as one point. */
const AxesChart: React.FC<{ cc: number; hd: number; label: string; color: string }> = ({ cc, hd, label, color }) => {
  const S = 220;
  const pad = 26;
  const inner = S - pad * 2;
  const px = pad + ((cc + 100) / 200) * inner;
  const py = pad + (1 - (hd + 100) / 200) * inner;
  return (
    <figure className="flex flex-col items-center gap-2">
      <svg viewBox={`0 0 ${S} ${S}`} className="w-full max-w-[240px]" role="img" aria-label={`전술 좌표: 통제-혼돈 ${cc}, 높음-깊음 ${hd}`}>
        <rect x={pad} y={pad} width={inner} height={inner} fill="#0f0f10" stroke="rgba(237,237,237,0.10)" rx={6} />
        <line x1={S / 2} y1={pad} x2={S / 2} y2={S - pad} stroke="rgba(237,237,237,0.14)" />
        <line x1={pad} y1={S / 2} x2={S - pad} y2={S / 2} stroke="rgba(237,237,237,0.14)" />
        <text x={S / 2} y={pad - 9} textAnchor="middle" fontSize={11} fill="#a1a1a6">High · 높은 블록</text>
        <text x={S / 2} y={S - pad + 17} textAnchor="middle" fontSize={11} fill="#a1a1a6">Deep · 낮은 블록</text>
        <text x={pad - 6} y={S / 2} textAnchor="middle" fontSize={11} fill="#a1a1a6" transform={`rotate(-90 ${pad - 8} ${S / 2})`}>Chaos</text>
        <text x={S - pad + 8} y={S / 2} textAnchor="middle" fontSize={11} fill="#a1a1a6" transform={`rotate(90 ${S - pad + 10} ${S / 2})`}>Control</text>
        <circle cx={px} cy={py} r={7} fill={color} />
        <text x={px} y={py - 12} textAnchor="middle" fontSize={11} fill="#ededed" className="tabular-nums">
          {cc > 0 ? '+' : ''}
          {Math.round(cc)} / {hd > 0 ? '+' : ''}
          {Math.round(hd)}
        </text>
      </svg>
      <figcaption className="text-[13px] font-medium text-ink">{label}</figcaption>
    </figure>
  );
};

const Stat: React.FC<{ label: string; value: number; unit: string }> = ({ label, value, unit }) => (
  <div className="flex flex-col gap-1 rounded-lg border border-line px-3 py-2.5">
    <span className="label">{label}</span>
    <span className="text-[20px] font-medium leading-none tabular-nums text-ink">
      {value.toFixed(1)}
      <span className="ml-0.5 text-[12px] text-muted">{unit}</span>
    </span>
  </div>
);

export const Layer1Dashboard: React.FC<{ l1: Layer1Identity; meta: ReportMeta; color: string }> = ({ l1, meta, color }) => {
  const ch = l1.block_metrics.channel_usage_pct;
  const maxCh = Math.max(1, ...ch);
  return (
    <section className="panel grid grid-cols-1 gap-6 p-5 lg:grid-cols-12" aria-labelledby="layer1-title" data-testid="layer1">
      <div className="flex flex-col gap-3 lg:col-span-3">
        <h2 id="layer1-title" className="panel-title">
          Layer 1 · 팀 정체성
        </h2>
        <AxesChart cc={l1.tactical_axes.control_chaos} hd={l1.tactical_axes.high_deep} label={l1.tactical_axes.quadrant_label} color={color} />
      </div>

      <div className="flex flex-col gap-4 lg:col-span-4">
        <div className="grid grid-cols-3 gap-2">
          <Stat label="평균 수비 라인" value={l1.block_metrics.avg_defensive_line_m} unit="m" />
          <Stat label="세로 간격" value={l1.block_metrics.vertical_compactness_m} unit="m" />
          <Stat label="가로 폭" value={l1.block_metrics.horizontal_width_m} unit="m" />
        </div>
        <div className="flex flex-col gap-2">
          <span className="label">공격 시 공이 머문 채널 (왼쪽 → 오른쪽)</span>
          <div className="flex h-28 items-end gap-2" role="img" aria-label={`채널 점유: ${CHANNELS.map((c, i) => `${c} ${ch[i]}%`).join(', ')}`}>
            {CHANNELS.map((c, i) => (
              <div key={c} className="flex flex-1 flex-col items-center gap-1" title={`${CHANNEL_KO[c]} ${ch[i].toFixed(1)}%`}>
                <span className="text-[12px] tabular-nums text-ink-2">{ch[i].toFixed(0)}%</span>
                <div className="w-full rounded-t-sm" style={{ height: `${(ch[i] / maxCh) * 64}px`, background: color, opacity: 0.35 + 0.65 * (ch[i] / maxCh) }} />
                <span className="text-[11px] text-muted">{c}</span>
              </div>
            ))}
          </div>
        </div>
        <p className="text-[12px] leading-relaxed text-muted">
          {meta.camera_type === 'broadcast' ? '중계화면' : '전술캠'} · {meta.analyzed_minutes.toFixed(0)}분 분석 · 화면에 보인 선수 평균 {meta.avg_observed_players.toFixed(1)}명
          {meta.notes ? ` · ${meta.notes}` : ''}
        </p>
      </div>

      <div className="flex flex-col gap-4 lg:col-span-5">
        <div className="rounded-xl border border-line bg-sunk p-4" data-testid="exec-summary">
          <h3 className="mb-2 text-[13px] font-semibold text-ink">코치진 1분 오프닝</h3>
          <ol className="flex list-decimal flex-col gap-1.5 pl-4 text-[13.5px] leading-relaxed text-ink">
            {l1.executive_summary.map((s, i) => (
              <li key={i}>{s || <span className="text-muted">(LLM 해석 전)</span>}</li>
            ))}
          </ol>
        </div>
        {l1.slot_hubs.length > 0 && (
          <div className="flex flex-col gap-2">
            <span className="label">허브 슬롯 (선수 ID 대신 포지션 자리 기준)</span>
            <ul className="flex flex-col gap-2">
              {l1.slot_hubs.map((h) => (
                <li key={h.slot} className="flex items-start gap-2.5 text-[13px]">
                  <PositionBadge position={h.slot} />
                  <div className="flex flex-col">
                    <span className="font-medium text-ink">
                      {h.role_label}
                      {h.involvement_pct != null && <span className="ml-2 text-[12px] font-normal tabular-nums text-muted">관여 {h.involvement_pct.toFixed(1)}%</span>}
                    </span>
                    <span className="leading-relaxed text-ink-2">{h.centrality_note}</span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
};
