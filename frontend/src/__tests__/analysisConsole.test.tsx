import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { AnalysisConsole } from '../report/AnalysisConsole';
import { cleanup } from '@testing-library/react';
afterEach(()=>{cleanup();vi.unstubAllGlobals();localStorage.clear();});
test('waits for explicit switch approval before sending a decision',async()=>{
  localStorage.setItem('tactix_backend_url','http://localhost:8100');
  const job={id:'j1',status:'awaiting_approval',revision:3,provider:'gemini',reason:'quota',config:{match:'A-B',half:'first'},checkpoint:{until:30},history:[],result:null};
  const fetcher=vi.fn(async(url:string,options?:RequestInit)=>({ok:true,json:async()=>url.endsWith('/config')?{providers:{claude:true}}:options?.method==='POST'?job:[job]}));
  vi.stubGlobal('fetch',fetcher);
  render(<AnalysisConsole onReport={()=>{}}/>);
  fireEvent.change(screen.getByLabelText('제어 토큰 (이 화면에서만 사용)'),{target:{value:'secret'}});
  fireEvent.click(screen.getByText('연결 및 이전 작업 불러오기'));
  await screen.findByText('사용자 승인 대기');
  fireEvent.click(screen.getByText('다른 AI로 인계'));
  expect(fetcher.mock.calls.filter(c=>c[1]?.method==='POST')).toHaveLength(0);
  fireEvent.click(screen.getByText('선택한 AI 실행 및 인계 승인'));
  await waitFor(()=>expect(fetcher.mock.calls.filter(c=>c[1]?.method==='POST')).toHaveLength(1));
  const call=fetcher.mock.calls.find(c=>c[1]?.method==='POST')!;
  expect(JSON.parse(call[1]!.body as string)).toMatchObject({action:'switch',approved:true,revision:3});
  expect(localStorage.getItem('secret')).toBeNull();
});
test('offers only one half and requires boundary confirmation to start',()=>{
  render(<AnalysisConsole onReport={()=>{}}/>);
  const half=screen.getByLabelText('분석 하프') as HTMLSelectElement;
  expect(Array.from(half.options).map(x=>x.value)).toEqual(['first','second']);
  expect(screen.getByText('분석 시작')).toBeDisabled();
});
