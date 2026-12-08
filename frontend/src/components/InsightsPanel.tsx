import { FileDown, ImageDown } from 'lucide-react';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { buildInsights, type DiagramColors, drawInsightDiagram, type Insight } from '../engine/insights';
import { useProjectStore } from '../store/projectStore';
import { tokens } from '../theme/tokens';

const TEAM_NAME = { home: '우리팀', away: '상대팀' } as const;
const DIAGRAM_W = 220;
const DIAGRAM_H = 320;

function colors(side: 'home' | 'away'): DiagramColors {
  return {
    team: side === 'home' ? tokens.home : tokens.away,
    other: side === 'home' ? tokens.away : tokens.home,
    accent: tokens.accent,
    danger: '#ff6b70',
    grass: tokens.board.grass,
    line: 'rgba(255,255,255,0.55)',
    text: 'rgba(255,255,255,0.9)',
    font: tokens.font,
  };
}

const METRIC_LABEL: Record<string, string> = {
  attack_shape: '공격 구조',
  defense_shape: '수비 구조',
  attack_width_m: '공격 폭(m)',
  defense_width_m: '수비 폭(m)',
  attack_height_m: '공격 무게중심(m)',
  defense_height_m: '수비 무게중심(m)',
  final_third_entries: '마지막 3분의 1 진입',
  main_lane: '주 진입 경로',
  passes: '연결된 패스',
  back_passes: '백패스',
  hub_1: '핵심 연결고리',
  turnovers_won: '볼 탈취',
  turnovers_lost: '볼 상실',
  won_high: '높은 지역 탈취',
  counters: '15m+ 역습',
  avg_defensive_transition_sec: '수비 전환 평균(초)',
};

const Diagram: React.FC<{ ins: Insight; side: 'home' | 'away' }> = ({ ins, side }) => {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = DIAGRAM_W * dpr;
    cv.height = DIAGRAM_H * dpr;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawInsightDiagram(ctx, ins, DIAGRAM_W, DIAGRAM_H, colors(side));
  }, [ins, side]);
  return <canvas ref={ref} style={{ width: DIAGRAM_W, height: DIAGRAM_H }} className="shrink-0 rounded-lg bg-sunk" aria-label={`${ins.title} 그림`} />;
};

/** One section as an image (text left, diagram right) for PNG/PDF export. */
function renderSection(ins: Insight, side: 'home' | 'away', scale = 2): HTMLCanvasElement {
  const W = 1000;
  const H = 400;
  const cv = document.createElement('canvas');
  cv.width = W * scale;
  cv.height = H * scale;
  const ctx = cv.getContext('2d')!;
  ctx.scale(scale, scale);
  ctx.fillStyle = tokens.card;
  ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = tokens.ink;
  ctx.font = `600 22px ${tokens.font}`;
  ctx.textBaseline = 'top';
  ctx.fillText(ins.title, 32, 32);
  ctx.font = `400 16px ${tokens.font}`;
  ctx.fillStyle = tokens.ink2;
  // wrap Korean text by characters
  const maxW = 640;
  let line = '';
  let y = 76;
  for (const ch of ins.summary_text) {
    if (ctx.measureText(line + ch).width > maxW) {
      ctx.fillText(line, 32, y);
      line = ch === ' ' ? '' : ch;
      y += 26;
    } else line += ch;
  }
  if (line) ctx.fillText(line, 32, y);
  y += 44;
  ctx.font = `400 13px ${tokens.font}`;
  let x = 32;
  for (const [k, v] of Object.entries(ins.metrics)) {
    if (v == null || !METRIC_LABEL[k]) continue;
    const txt = `${METRIC_LABEL[k]} ${v}`;
    const tw = ctx.measureText(txt).width + 20;
    if (x + tw > 32 + maxW) {
      x = 32;
      y += 32;
    }
    ctx.strokeStyle = 'rgba(237,237,237,0.14)';
    ctx.beginPath();
    ctx.roundRect(x, y - 6, tw, 26, 6);
    ctx.stroke();
    ctx.fillStyle = tokens.ink;
    ctx.fillText(txt, x + 10, y);
    x += tw + 8;
  }
  ctx.save();
  ctx.translate(W - 32 - DIAGRAM_W * 1.1, (H - DIAGRAM_H * 1.1) / 2);
  ctx.scale(1.1, 1.1);
  drawInsightDiagram(ctx, ins, DIAGRAM_W, DIAGRAM_H, colors(side));
  ctx.restore();
  return cv;
}

export const InsightsPanel: React.FC = () => {
  const { metrics, tracks, projectState, selectedTeam, setSelectedTeam } = useProjectStore();
  const [busy, setBusy] = useState<string | null>(null);
  const insights = useMemo(() => metrics?.insights ?? (metrics ? buildInsights(metrics, tracks, projectState) : null), [metrics, tracks, projectState]);
  const list: Insight[] = insights?.[selectedTeam] ?? [];

  const fileBase = `tactix_insights_${TEAM_NAME[selectedTeam]}`;

  const exportPng = () => {
    const secs = list.map((ins) => renderSection(ins, selectedTeam));
    const header = 96;
    const out = document.createElement('canvas');
    out.width = secs[0].width;
    out.height = header * 2 + secs.reduce((s, c) => s + c.height, 0);
    const ctx = out.getContext('2d')!;
    ctx.fillStyle = tokens.bg;
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.fillStyle = tokens.ink;
    ctx.font = `600 40px ${tokens.font}`;
    ctx.textBaseline = 'middle';
    ctx.fillText(`${TEAM_NAME[selectedTeam]} 분석 인사이트`, 64, header);
    let y = header * 2;
    for (const c of secs) {
      ctx.drawImage(c, 0, y);
      y += c.height;
    }
    out.toBlob((b) => {
      if (!b) return;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(b);
      a.download = `${fileBase}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }, 'image/png');
  };

  const exportPdf = async () => {
    setBusy('PDF 만드는 중');
    try {
      const { jsPDF } = await import('jspdf');
      const doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
      const pageW = 210;
      const margin = 12;
      const imgW = pageW - margin * 2;
      const imgH = imgW * 0.4;
      // Korean text is drawn into the images, so no font embedding is needed
      const title = document.createElement('canvas');
      title.width = 2000;
      title.height = 120;
      const tctx = title.getContext('2d')!;
      tctx.fillStyle = '#ffffff';
      tctx.fillRect(0, 0, 2000, 120);
      tctx.fillStyle = '#141415';
      tctx.font = `600 56px ${tokens.font}`;
      tctx.textBaseline = 'middle';
      tctx.fillText(`${TEAM_NAME[selectedTeam]} 분석 인사이트`, 0, 60);
      doc.addImage(title.toDataURL('image/jpeg', 0.92), 'JPEG', margin, margin, imgW, imgW * 0.06);
      let y = margin + imgW * 0.06 + 6;
      list.forEach((ins) => {
        if (y + imgH > 297 - margin) {
          doc.addPage();
          y = margin;
        }
        doc.addImage(renderSection(ins, selectedTeam).toDataURL('image/jpeg', 0.9), 'JPEG', margin, y, imgW, imgH);
        y += imgH + 6;
      });
      doc.save(`${fileBase}.pdf`);
    } finally {
      setBusy(null);
    }
  };

  if (!metrics) {
    return <section className="panel px-4 py-6 text-[13px] text-ink-2">영상을 올리거나 샘플을 불러오면 분석 인사이트가 나와요</section>;
  }

  return (
    <section className="panel flex flex-col gap-4 p-4" aria-label="분석 인사이트">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="seg" role="group" aria-label="팀">
          {(['home', 'away'] as const).map((tm) => (
            <button key={tm} type="button" className="seg-btn" aria-pressed={selectedTeam === tm} onClick={() => setSelectedTeam(tm)}>
              <span className="team-dot" style={{ background: tm === 'home' ? tokens.home : tokens.away }} />
              {TEAM_NAME[tm]}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          {busy && <span className="text-[12px] text-ink-2">{busy}</span>}
          <button type="button" className="btn-secondary btn-sm" onClick={exportPng} disabled={!list.length}>
            <ImageDown size={16} strokeWidth={1.5} />
            PNG로 내보내기
          </button>
          <button type="button" className="btn-secondary btn-sm" onClick={exportPdf} disabled={!list.length || !!busy}>
            <FileDown size={16} strokeWidth={1.5} />
            PDF로 내보내기
          </button>
        </div>
      </header>

      {list.map((ins) => (
        <article key={ins.id} className="flex flex-col gap-4 rounded-xl border border-line bg-sunk p-4 sm:flex-row sm:items-start">
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            <h3 className="text-[15px] font-medium text-ink">{ins.title}</h3>
            <p className="max-w-[62ch] text-[14px] leading-relaxed text-ink-2">{ins.summary_text}</p>
            <ul className="flex flex-wrap gap-1.5">
              {Object.entries(ins.metrics)
                .filter(([k, v]) => v != null && METRIC_LABEL[k])
                .map(([k, v]) => (
                  <li key={k} className="inline-flex h-7 items-center gap-1.5 rounded-md border border-line px-2.5 text-[12px] tabular-nums">
                    <span className="text-muted">{METRIC_LABEL[k]}</span>
                    <span className="text-ink">{String(v)}</span>
                  </li>
                ))}
            </ul>
          </div>
          <Diagram ins={ins} side={selectedTeam} />
        </article>
      ))}
    </section>
  );
};
