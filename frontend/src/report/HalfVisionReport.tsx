import React, { useState } from 'react';
export interface HalfReport {
  schema:'tactix.half/1'; match:string; team:string; half:string; sampling_fps:number;
  limitations:string[];
  chunks:{source_index:number;start_sec:number;end_sec:number;provider:string;model:string;scenes:{start_sec:number;end_sec:number;state:string;phase:string|null;third:string|null;structure:string;height:string;observation:string;uncertainty:string;evidence_seconds:number[]}[]}[];
}
const states:Record<string,string>={in_play:'인플레이',stoppage:'경기 중단',advertisement:'광고',break:'휴식',replay:'리플레이',unknown:'판단 불가'};
const phases:Record<string,string>={attack:'공격',attack_defense:'공격→수비',defense:'수비',defense_attack:'수비→공격'};
const thirds:Record<string,string>={first:'퍼스트 서드',middle:'미들 서드',final:'파이널 서드'};
const clock=(s:number)=>`${Math.floor(s/60)}:${String(Math.floor(s%60)).padStart(2,'0')}`;
export function HalfVisionReport({report}:{report:HalfReport}) {
 const [excluded,setExcluded]=useState(false);
 const scenes=report.chunks.flatMap(c=>c.scenes.map(s=>({...s,source:c.source_index,provider:c.provider,model:c.model})));
 const rows=scenes.filter(s=>excluded||s.state==='in_play');
 const download=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='tactix-half-analysis.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 return <article className="space-y-4 border-t border-line pt-5" aria-label="실영상 AI 분석 결과">
  <div className="flex flex-wrap justify-between gap-2"><div><h3 className="text-lg font-semibold">{report.match} · {report.half==='first'?'전반':'후반'} 분석</h3><p className="text-sm text-ink-2">{report.team} · {report.sampling_fps}fps 표본 영상 분석 · {report.chunks.length}개 구간</p></div><button className="btn-secondary" onClick={download}>결과 JSON 내려받기</button></div>
  <div className="text-sm text-ink-2">{report.limitations.map(l=><p key={l}>{l}</p>)}</div>
  <label className="flex gap-2 text-sm"><input type="checkbox" checked={excluded} onChange={e=>setExcluded(e.target.checked)}/>제외 구간·판단 불가 포함 ({scenes.length- scenes.filter(s=>s.state==='in_play').length}개)</label>
  {!rows.length&&<p>확인 가능한 인플레이 장면이 없습니다. 제외 구간을 확인하세요.</p>}
  {rows.map((s,i)=><section key={`${s.source}-${s.start_sec}-${i}`} className="rounded-xl border border-line p-4 space-y-2">
   <div className="flex flex-wrap gap-2 text-xs"><span className="chip">영상 {s.source+1} · {clock(s.start_sec)}–{clock(s.end_sec)}</span><span>{states[s.state]} · {s.phase?phases[s.phase]:'국면 미확정'} · {s.third?thirds[s.third]:'위치 미확정'}</span></div>
   <p>{s.observation}</p>
   {s.state==='in_play'&&<div className="grid md:grid-cols-2 gap-3 text-sm"><div><strong>구조</strong><p className="text-ink-2 whitespace-pre-line">{s.structure||'확인 불가'}</p></div><div><strong>높이</strong><p className="text-ink-2 whitespace-pre-line">{s.height||'확인 불가'}</p></div></div>}
   {s.uncertainty&&<p className="text-sm text-amber-200">추정·한계: {s.uncertainty}</p>}
   <p className="text-xs text-muted">근거 영상 시각: {s.evidence_seconds.map(clock).join(', ')} · {s.provider} / {s.model}</p>
  </section>)}
 </article>;
}
