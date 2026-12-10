import React, { useEffect, useRef, useState } from 'react';
import { HalfVisionReport, type HalfReport } from './HalfVisionReport';
import { getSavedBackendUrl, saveBackendUrl } from '../api/client';

type Provider = 'gpt' | 'gemini' | 'claude' | 'codex' | 'antigravity';
const providers: Provider[] = ['gpt', 'gemini', 'claude', 'codex', 'antigravity'];
const names: Record<Provider,string> = {gpt:'GPT',gemini:'Gemini',claude:'Claude',codex:'Codex',antigravity:'Antigravity'};
type Source = {kind:'youtube'|'upload';reference:string;name:string;start_sec:number;end_sec:number;phase:string;third:string};
type Job = {id:string;status:string;revision:number;provider:Provider;reason:string|null;result:unknown;checkpoint:unknown;config:{half:string;match:string};history:{event:string;provider:Provider;at:number}[]};
const statuses:Record<string,string>={running:'분석 실행 중',awaiting_approval:'사용자 승인 대기',completed:'분석 완료',cancelled:'취소됨'};

export function AnalysisConsole({onReport}:{onReport:(data:unknown,name:string)=>unknown}) {
  const [base,setBase]=useState(()=>getSavedBackendUrl()||import.meta.env.VITE_TACTIX_SERVER_URL||'');
  const [token,setToken]=useState('');
  const [connected,setConnected]=useState(false);
  const [available,setAvailable]=useState<Record<string,boolean>>({});
  const [jobs,setJobs]=useState<Job[]>([]);
  const [error,setError]=useState('');
  const [halfReport,setHalfReport]=useState<HalfReport|null>(null);
  const [busy,setBusy]=useState(false);
  const [provider,setProvider]=useState<Provider>('gemini');
  const [next,setNext]=useState<Provider>('claude');
  const [switching,setSwitching]=useState(false);
  const [mode,setMode]=useState('youtube');
  const [url,setUrl]=useState('');
  const [sources,setSources]=useState<Source[]>([]);
  const [half,setHalf]=useState('first');
  const [camera,setCamera]=useState('broadcast');
  const [match,setMatch]=useState('');
  const [team,setTeam]=useState('');
  const [added,setAdded]=useState(0);
  const [confirmed,setConfirmed]=useState(false);
  const [instructions,setInstructions]=useState('');
  const [start,setStart]=useState(0);
  const [end,setEnd]=useState(2700);
  const opened=useRef('');
  const active=jobs.find(j=>['running','awaiting_approval'].includes(j.status));
  const visible=active ?? jobs[0];
  const api=async(path:string,init:RequestInit={})=>{
    if (!/^https?:\/\//.test(base)) throw new Error('분석 서버의 HTTP(S) 주소를 입력하세요.');
    const response=await fetch(`${base.replace(/\/$/,'')}/api/analysis${path}`,{...init,headers:{Authorization:`Bearer ${token}`,...init.headers}});
    const data=await response.json();
    if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));
    return data;
  };
  const run=async(fn:()=>Promise<void>)=>{setBusy(true);setError('');try{await fn();}catch(e){setError(String(e instanceof Error?e.message:e));}finally{setBusy(false);}};
  const refresh=async()=>{setJobs(await api('/jobs'));};
  useEffect(()=>{
    if (!connected) return;
    let disposed=false;
    const tick=async()=>{try{const list=await api('/jobs');if(!disposed)setJobs(list);}catch(e){if(!disposed)setError(String(e));}};
    const timer=setInterval(tick,2500);
    return()=>{disposed=true;clearInterval(timer);};
  },[connected,base,token]);
  useEffect(()=>{
    if (visible?.status==='completed' && visible.result && opened.current!==visible.id){
      opened.current=visible.id;
      if ((visible.result as {schema?:string}).schema==='tactix.half/1'){setHalfReport(visible.result as HalfReport);return;}
      onReport(visible.result,`${visible.config.match} · ${visible.config.half==='first'?'전반':'후반'}`);
    }
  },[visible,onReport]);
  const changeSource=(index:number,key:keyof Source,value:string|number)=>setSources(rows=>rows.map((s,i)=>i===index?{...s,[key]:value}:s));
  const submit=()=>run(async()=>{
    const selected=mode==='youtube'?[{kind:'youtube',reference:url,start_sec:start,end_sec:end}]:sources.map(({name,...s})=>s);
    await api('/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({match,team,half,added_seconds:added,boundaries_confirmed:confirmed,camera,provider,source_mode:mode==='clips'?'clips':'single',sources:selected,instructions})});
    await refresh();
  });
  const decide=(action:string)=>run(async()=>{
    if(!active)return;
    await api(`/jobs/${active.id}/decision`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,revision:active.revision,approved:true,...(action==='switch'?{provider:next}:{})})});
    setSwitching(false);await refresh();
  });
  const field=(title:string,child:React.ReactNode)=><label className="flex flex-col gap-1 text-sm text-ink-2">{title}{child}</label>;
  return <section className="panel p-5 space-y-5" aria-label="한 하프 AI 분석">
    <div className="flex flex-wrap justify-between gap-3"><div><p className="text-xs text-muted">TACTIX / ANALYSIS CONTROL</p><h2 className="text-xl font-semibold">한 하프 AI 분석</h2><p className="text-sm text-ink-2">전반 또는 후반 하나씩. AI가 멈추면 다음 실행은 직접 결정합니다.</p></div><span className="chip">45분 + 추가시간</span></div>
    <details open={!connected}><summary className="cursor-pointer">분석 서버 연결 {connected?'· 연결됨':'· 연결 필요'}</summary><div className="grid gap-3 md:grid-cols-3 mt-3">
      {field('서버 주소',<input className="field" value={base} placeholder="http://127.0.0.1:8100" onChange={e=>{setBase(e.target.value);setConnected(false);setJobs([]);}}/>)}
      {field('제어 토큰 (이 화면에서만 사용)',<input type="password" autoComplete="off" className="field" value={token} onChange={e=>{setToken(e.target.value);setConnected(false);setJobs([]);}}/>)}
      <button className="btn-secondary self-end" disabled={busy} onClick={()=>run(async()=>{const c=await api('/config');setAvailable(c.providers);await refresh();saveBackendUrl(base);setConnected(true);})}>연결 및 이전 작업 불러오기</button>
    </div><p className="text-xs text-muted mt-2">GitHub Pages는 화면을 제공합니다. 영상 처리와 AI 실행은 연결된 분석 서버가 담당합니다.</p><a className="text-sm underline text-ink-2" href="https://github.com/leeandlee0713/tactix-studio/blob/main/docs/ACCOUNT_SETUP.md" target="_blank" rel="noreferrer">계정·토큰 설정 안내</a></details>
    <p className="text-sm text-ink-2">영상 API 분석은 30초씩 1fps로 확인합니다. 45분 기준 약 90회 요청·2,700프레임이며 제공사 API 요금이 발생합니다. 정밀 추적 수치는 별도 측정 전까지 표시하지 않습니다.</p>
    <p className="text-xs text-muted">YouTube URL은 Gemini 공식 영상 입력을 사용합니다. 업로드 파일은 GPT·Gemini·Claude·로컬 Codex를 지원합니다. Antigravity는 별도 실행 연결이 필요합니다.</p>
    <fieldset disabled={busy||!!active} className="space-y-4">
      <div className="grid gap-3 md:grid-cols-3">
        {field('경기',<input className="field" value={match} onChange={e=>setMatch(e.target.value)} placeholder="경기 이름"/>)}
        {field('분석 대상 팀',<input className="field" value={team} onChange={e=>setTeam(e.target.value)} placeholder="우리 팀"/>)}
        {field('입력 방식',<select className="field" value={mode} onChange={e=>{setMode(e.target.value);setSources([]);setConfirmed(false);}}><option value="youtube">YouTube 영상</option><option value="upload">영상파일 하나</option><option value="clips">유형별 영상 여러 개</option></select>)}
      </div>
      {mode==='youtube'?<div className="grid gap-3 md:grid-cols-3">
        {field('YouTube URL',<input className="field" value={url} onChange={e=>setUrl(e.target.value)}/>)}
        {field('영상 속 하프 시작 (초)',<input type="number" min="0" className="field" value={start} onChange={e=>{setStart(+e.target.value);setConfirmed(false);}}/>)}
        {field('영상 속 하프 종료 (초)',<input type="number" min="1" className="field" value={end} onChange={e=>{setEnd(+e.target.value);setConfirmed(false);}}/>)}
      </div>:<div className="space-y-2">
        {field('영상 업로드',<input type="file" accept="video/*,.mkv" multiple={mode==='clips'} disabled={!connected} onChange={e=>{const files=Array.from(e.target.files??[]);void run(async()=>{const rows:Source[]=[];for(const file of files){const body=new FormData();body.append('file',file);const u=await api('/uploads',{method:'POST',body});rows.push({kind:'upload',reference:u.id,name:u.name,start_sec:0,end_sec:Math.min(u.duration_sec,2700),phase:'attack',third:'first'});}setSources(rows);setConfirmed(false);});}}/>)}
        {sources.map((s,i)=><div className="grid gap-2 md:grid-cols-5" key={s.reference}><span className="truncate self-center" title={s.name}>{s.name}</span>
          {field('시작 (초)',<input className="field" type="number" min="0" value={s.start_sec} onChange={e=>{changeSource(i,'start_sec',+e.target.value);setConfirmed(false);}}/>)}
          {field('종료 (초)',<input className="field" type="number" min="1" value={s.end_sec} onChange={e=>{changeSource(i,'end_sec',+e.target.value);setConfirmed(false);}}/>)}
          {mode==='clips'&&<>{field('국면',<select className="field" value={s.phase} onChange={e=>changeSource(i,'phase',e.target.value)}><option value="attack">공격</option><option value="attack_defense">공격→수비</option><option value="defense">수비</option><option value="defense_attack">수비→공격</option></select>)}{field('위치',<select className="field" value={s.third} onChange={e=>changeSource(i,'third',e.target.value)}><option value="first">퍼스트 서드</option><option value="middle">미들 서드</option><option value="final">파이널 서드</option></select>)}</>}
        </div>)}
      </div>}
      <div className="grid gap-3 md:grid-cols-4">
        {field('분석 AI',<select className="field" value={provider} onChange={e=>setProvider(e.target.value as Provider)}>{providers.map(p=><option key={p} value={p}>{names[p]}{connected&&!available[p]?' · 실행 연결 필요':''}</option>)}</select>)}
        {field('카메라',<select className="field" value={camera} onChange={e=>setCamera(e.target.value)}><option value="broadcast">TV 중계카메라</option><option value="tactical">전술카메라</option></select>)}
        {field('분석 하프',<select className="field" value={half} onChange={e=>{setHalf(e.target.value);setConfirmed(false);}}><option value="first">전반만</option><option value="second">후반만</option></select>)}
        {field('해당 하프 추가시간 (초)',<input type="number" min="0" max="1800" className="field" value={added} onChange={e=>{setAdded(+e.target.value);setConfirmed(false);}}/>)}
      </div>
      {field('추가 분석 지침',<textarea className="field h-20 py-2" value={instructions} onChange={e=>setInstructions(e.target.value)} placeholder="확인하고 싶은 전술적 특징을 입력하세요."/>)}
      <p className="text-xs text-muted">필수: 인플레이만 집계 · 중단/광고/휴식/리플레이 제외 · 실제 장면 3회 이상만 패턴 인정 · 관측/추정/판단 불가 구분</p>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>입력한 시작·종료 구간이 같은 경기의 선택한 한 하프에만 속함을 확인했습니다.</label>
      <button className="btn-primary" disabled={!connected||!confirmed||!match.trim()||!team.trim()||(mode==='youtube'?!url:!sources.length)} onClick={submit}>분석 시작</button>
    </fieldset>
    <details><summary className="cursor-pointer text-sm">추천 계산 기준 · half-v1</summary><ul className="text-sm text-ink-2 list-disc pl-5 mt-2 space-y-1"><li>공 위치로 서드 분류, 길이 6 × 폭 3의 18 Zone</li><li>정지 소유: 속도 0.3m/s 이하가 1초 이상 유지된 구간 (검증 전 추천값)</li><li>이동: 패스 또는 연속 운반 1회. 길이 제한 없음. 대각선 30~60°는 별도 분류</li><li>선수 간격: 관측 가능한 선수쌍의 시간 가중 평균. 팀 높이: 필드 선수 x좌표 중앙값, 골키퍼 별도</li><li>실제 규격·좌표 보정 없이는 미터 수치 확정 금지. 국면 전환은 안정된 구조 형성 시 종료</li><li>기준은 작업에 저장되며 AI 인계 시 그대로 전달됩니다.</li></ul></details>
    {error&&<p role="alert" className="text-red-300 whitespace-pre-wrap">{error}</p>}
    {visible&&<div className="rounded-xl border border-line p-4 space-y-3" aria-live="polite"><div className="flex justify-between gap-3"><strong>{statuses[visible.status]}</strong><span>{names[visible.provider]} · {visible.config.half==='first'?'전반':'후반'}</span></div>
      <p className="text-sm">{visible.config.match}</p>
      {visible.reason&&<p className="text-amber-200 text-sm">{visible.reason}</p>}
      {active?.status==='awaiting_approval'&&<><p className="text-sm text-ink-2">승인 전에는 재시도하거나 다른 AI를 실행하지 않습니다. 저장된 결과와 기준을 이어받습니다.</p><div className="flex flex-wrap gap-2"><button className="btn-primary" disabled={busy} onClick={()=>decide('keep')}>현재 AI 유지 · 재개 승인</button><button className="btn-secondary" disabled={busy} onClick={()=>{setNext(providers.find(p=>p!==active.provider)!);setSwitching(true);}}>다른 AI로 인계</button><button className="btn-ghost" disabled={busy} onClick={()=>decide('cancel')}>작업 취소</button></div>
        {switching&&<div className="flex flex-wrap gap-2"><select aria-label="인계 대상 AI" className="field" value={next} onChange={e=>setNext(e.target.value as Provider)}>{providers.filter(p=>p!==active.provider).map(p=><option key={p} value={p}>{names[p]}{!available[p]?' · 연결 필요':''}</option>)}</select><button className="btn-primary" disabled={busy} onClick={()=>decide('switch')}>선택한 AI 실행 및 인계 승인</button><button className="btn-ghost" onClick={()=>setSwitching(false)}>돌아가기</button></div>}</>}
      <details><summary className="text-sm cursor-pointer">진행 기록 · 저장된 체크포인트</summary><pre className="text-xs overflow-auto max-h-48 mt-2">{JSON.stringify({checkpoint:visible.checkpoint,history:visible.history},null,2)}</pre></details>
    </div>}
    {jobs.filter(j=>j.status==='completed').length>0&&<div className="flex gap-2 flex-wrap">{jobs.filter(j=>j.status==='completed').map(j=><button className="btn-secondary" key={j.id} onClick={()=>{if((j.result as {schema?:string}).schema==='tactix.half/1')setHalfReport(j.result as HalfReport);else onReport(j.result,j.config.match);}}>{j.config.match} · {j.config.half==='first'?'전반':'후반'} 결과 열기</button>)}</div>}
    {halfReport&&<HalfVisionReport report={halfReport}/>}
  </section>;
}
