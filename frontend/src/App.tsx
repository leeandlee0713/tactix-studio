import React, { useEffect, useState } from 'react';
import { api } from './api/client';
import { CalibrationTool } from './components/CalibrationTool';
import { MetricsPanel } from './components/MetricsPanel';
import { RosterEditor } from './components/RosterEditor';
import { TacticalBoard } from './components/TacticalBoard';
import { TimelineEditor } from './components/TimelineEditor';
import { VideoWorkspace } from './components/VideoWorkspace';
import { analyzeVideoInBrowser } from './engine/browserVision';
import type { FormationName } from './engine/synthetic';
import { useProjectStore } from './store/projectStore';

export const App: React.FC = () => {
  const {
    jobId,
    jobStatus,
    backendUrl,
    projectState,
    setBackendUrl,
    setLocalVideoUrl,
    setJobLoaded,
    loadDemoLocal,
    setJobStatus,
    serializeProjectState,
    restoreProjectState,
  } = useProjectStore();

  const [ytUrl, setYtUrl] = useState('');
  const [ytStart, setYtStart] = useState(0);
  const [ytEnd, setYtEnd] = useState(300);
  const [demoForm, setDemoForm] = useState<FormationName>('4-4-2');
  const [notice, setNotice] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'roster' | 'calibration'>('roster');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [backendDraft, setBackendDraft] = useState(backendUrl);
  const [connTestMsg, setConnTestMsg] = useState<string | null>(null);

  // Restore last saved project or auto-load default 4-4-2 demo on first visit
  useEffect(() => {
    if (projectState) return;
    try {
      const saved = localStorage.getItem('tactix_last_project_state');
      if (saved) {
        const parsed = restoreProjectState(saved);
        if (parsed?.source?.dataset?.startsWith('demo-')) {
          setNotice(`이전 작업 복원됨 (${parsed.source.dataset})`);
          return;
        }
      }
    } catch {
      // ignore invalid storage
    }
    loadDemoLocal('4-4-2', 30);
  }, [projectState, restoreProjectState, loadDemoLocal]);

  // WebSocket + HTTP polling fallback when optional backend job is running
  useEffect(() => {
    if (!backendUrl || !jobId || !jobStatus || ['done', 'needs_calibration', 'error', 'cancelled'].includes(jobStatus.stage)) return;
    let closed = false;
    const onFinished = async (stage: string) => {
      if (closed) return;
      const res = await api.getResult(jobId);
      const tr = await api.getTracks(jobId);
      setJobLoaded(jobId, res.metrics, res.project_state, tr.tracks);
      setJobStatus(res.job);
      if (stage === 'needs_calibration') {
        setActiveTab('calibration');
        setNotice('분석 완료 (호모그래피 품질이 낮아 4점 보정을 권장합니다).');
      } else {
        setNotice('영상 분석이 완료되었습니다.');
      }
    };

    const wsBase = backendUrl.replace(/^http/i, 'ws');
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${wsBase}/ws/jobs/${jobId}`);
      ws.onmessage = async (ev) => {
        const msg = JSON.parse(ev.data);
        setJobStatus(msg);
        if (msg.stage === 'done' || msg.stage === 'needs_calibration') {
          await onFinished(msg.stage);
        }
      };
    } catch {
      // Fallback to HTTP polling below
    }

    const timer = window.setInterval(async () => {
      try {
        const st = await api.getJob(jobId);
        setJobStatus(st);
        setNotice(null);
        if (st.stage === 'done' || st.stage === 'needs_calibration') {
          window.clearInterval(timer);
          await onFinished(st.stage);
        } else if (st.stage === 'error' || st.stage === 'cancelled') {
          window.clearInterval(timer);
          setNotice(`작업 실패 (${st.stage}): ${st.message || st.error || '알 수 없는 오류'}`);
        }
      } catch {
        // retry on next tick
      }
    }, 2000);

    return () => {
      closed = true;
      window.clearInterval(timer);
      ws?.close();
    };
  }, [backendUrl, jobId, jobStatus?.stage, setJobLoaded, setJobStatus]);

  const handleLoadDemo = async () => {
    if (backendUrl) {
      setNotice('로컬 백엔드에서 데모 불러오는 중...');
      try {
        const res = await api.loadDemo(demoForm, 30);
        const full = await api.getResult(res.job_id);
        const tr = await api.getTracks(res.job_id);
        setJobLoaded(res.job_id, full.metrics, full.project_state, tr.tracks);
        setJobStatus(full.job);
        setNotice(`서버 데모 (${demoForm}) 로드 완료`);
        return;
      } catch (err: any) {
        setNotice(`서버 연결 실패 → 브라우저 단독 모드로 실행합니다 (${err.message})`);
      }
    }
    loadDemoLocal(demoForm, 30);
    setNotice(`브라우저 단독 데모 (${demoForm}) 로드 완료`);
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (backendUrl) {
      setNotice('백엔드 서버로 영상 업로드 및 분석 시작 중...');
      try {
        const res = await api.uploadVideo(file);
        useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.05 } });
        setNotice(`서버 분석 잡 시작됨 (${res.job_id})`);
        return;
      } catch (err: any) {
        setNotice(`서버 업로드 실패 → 브라우저 단독 분석으로 전환 (${err.message})`);
      }
    }
    setNotice('브라우저 내장 CV 엔진으로 영상 분석 중 (서버 불필요)...');
    try {
      const res = await analyzeVideoInBrowser(file, (p) => {
        setJobStatus({ stage: p.stage, progress: p.progress, message: p.message });
      });
      setLocalVideoUrl(res.videoUrl);
      setJobLoaded(null, res.metrics, res.projectState, res.tracks, res.frames);
      setNotice(`브라우저 영상 분석 완료: ${file.name}`);
    } catch (err: any) {
      setNotice(`영상 분석 오류: ${err.message}`);
    }
  };

  const handleYoutube = async () => {
    if (!ytUrl.trim()) return;
    if (!backendUrl) {
      setNotice(
        '단독 웹사이트 모드에서는 브라우저 보안(CORS)상 유튜브 직접 다운로드가 제한됩니다. 로컬 MP4/MOV 파일을 업로드하거나 우측 상단 [설정]에서 로컬 백엔드를 연결해 주세요.',
      );
      return;
    }
    setNotice('유튜브 구간 수집 시작...');
    try {
      const res = await api.startYoutube(ytUrl.trim(), ytStart, ytEnd);
      useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.02 } });
    } catch (err: any) {
      setNotice(`유튜브 수집 실패 (로컬 파일 업로드를 이용해 보세요): ${err.message}`);
    }
  };

  const handleExportProjectJson = () => {
    const json = serializeProjectState();
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `project_state_${projectState?.project_id ?? 'tactix'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleImportProjectJson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const parsed = restoreProjectState(text);
    if (backendUrl) {
      try {
        await api.importProjectState(parsed);
      } catch {
        // ignore if server offline
      }
    }
    setNotice(`프로젝트 복원됨 (${parsed.project_id})`);
  };

  return (
    <div className="min-h-screen p-4 md:p-6 max-w-[1440px] mx-auto flex flex-col gap-4">
      {/* Header */}
      <header className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-[11px] tracking-[0.25em] text-[#62d6a8] font-semibold">TACTIX STUDIO · v2.2</span>
            <span
              className={`px-2 py-0.5 rounded-full text-[10px] border ${
                backendUrl
                  ? 'border-[#22e1ff]/50 text-[#22e1ff] bg-[#22e1ff]/10'
                  : 'border-[#62d6a8]/50 text-[#62d6a8] bg-[#62d6a8]/10'
              }`}
            >
              {backendUrl ? '로컬 백엔드 연결됨' : '웹 단독 실행 모드 (서버 불필요)'}
            </span>
          </div>
          <h1 className="text-xl font-bold text-[#f3f6fb]">AI 축구 영상 전술분석 &amp; 2D 작전판</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            value={demoForm}
            onChange={(e) => setDemoForm(e.target.value as FormationName)}
            className="px-2.5 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740]"
          >
            {(['4-4-2', '4-3-3', '4-2-3-1', '3-5-2'] as FormationName[]).map((f) => (
              <option key={f} value={f}>
                데모 {f}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={handleLoadDemo}
            className="px-3 py-1.5 rounded-lg bg-[#22e1ff] text-[#062230] font-bold"
          >
            데모 불러오기
          </button>

          <label className="px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] hover:border-[#22e1ff] cursor-pointer">
            영상 업로드
            <input type="file" accept=".mp4,.mov,.mkv,.avi,.webm" onChange={handleUpload} className="hidden" />
          </label>

          <button
            type="button"
            onClick={handleExportProjectJson}
            disabled={!projectState}
            className="px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] disabled:opacity-40"
          >
            JSON 저장
          </button>
          <label className="px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] cursor-pointer">
            JSON 불러오기
            <input type="file" accept=".json" onChange={handleImportProjectJson} className="hidden" />
          </label>
          <button
            type="button"
            onClick={() => {
              setBackendDraft(backendUrl);
              setSettingsOpen(true);
            }}
            className="px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] hover:border-[#62d6a8] text-[#c5cee0]"
          >
            설정
          </button>
        </div>
      </header>

      {/* Settings Modal (like leecord-writer) */}
      {settingsOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-5 max-w-md w-full flex flex-col gap-3 text-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-[#f3f6fb]">실행 모드 &amp; 백엔드 설정</h2>
              <button type="button" onClick={() => setSettingsOpen(false)} className="text-[#8f9bb3] hover:text-white">
                ✕
              </button>
            </div>
            <p className="text-[#c5cee0] leading-relaxed">
              기본값(비어 있음)은 <strong className="text-[#62d6a8]">100% 브라우저 단독 실행 모드</strong>입니다.
              서버 설치 없이 정적 웹사이트 하나만으로 데모·로컬 MP4 분석·2D 작전판·지표 재계산·영상 내보내기를 모두 사용할 수 있습니다.
            </p>
            <label className="flex flex-col gap-1">
              <span className="text-[#8f9bb3]">선택적 로컬 FastAPI 백엔드 URL (유튜브 수집 / 90분 대용량용)</span>
              <input
                value={backendDraft}
                onChange={(e) => {
                  setBackendDraft(e.target.value);
                  setConnTestMsg(null);
                }}
                placeholder="비워 두면 브라우저 단독 모드 (예: http://127.0.0.1:8000)"
                className="px-3 py-2 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#f3f6fb]"
              />
            </label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setBackendDraft('http://127.0.0.1:8000');
                  setConnTestMsg(null);
                }}
                className="px-2.5 py-1 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#62d6a8]"
              >
                로컬 주소 자동 입력 (127.0.0.1:8000)
              </button>
              <button
                type="button"
                onClick={async () => {
                  const target = backendDraft.trim().replace(/\/+$/, '');
                  if (!target) {
                    setConnTestMsg('URL이 비어 있어 브라우저 단독 모드로 동작합니다.');
                    return;
                  }
                  setConnTestMsg('연결 확인 중...');
                  try {
                    const r = await fetch(`${target}/health`);
                    if (!r.ok) throw new Error(`HTTP ${r.status}`);
                    setConnTestMsg('✓ 로컬 백엔드 연결 정상! [저장]을 눌러 적용하세요.');
                  } catch (err: any) {
                    setConnTestMsg(`✕ 연결 실패: ${err.message} (로컬 백엔드 실행 여부 확인)`);
                  }
                }}
                className="px-2.5 py-1 rounded-lg bg-[#0e1626] border border-[#22e1ff]/60 text-[#22e1ff]"
              >
                연결 테스트
              </button>
            </div>
            {connTestMsg && <div className="text-[11px] text-[#c5cee0]">{connTestMsg}</div>}
            <div className="flex justify-between items-center pt-2">
              <button
                type="button"
                onClick={() => {
                  localStorage.removeItem('tactix_last_project_state');
                  setBackendUrl('');
                  setBackendDraft('');
                  setSettingsOpen(false);
                  setNotice('브라우저 단독 모드로 초기화되었습니다.');
                }}
                className="px-3 py-1.5 rounded-lg border border-[#ff5d8f]/50 text-[#ff5d8f]"
              >
                저장 초기화
              </button>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setSettingsOpen(false)}
                  className="px-3 py-1.5 rounded-lg border border-[#1b2740] text-[#8f9bb3]"
                >
                  취소
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBackendUrl(backendDraft);
                    setSettingsOpen(false);
                    setNotice(backendDraft.trim() ? `백엔드 연결 설정됨: ${backendDraft.trim()}` : '브라우저 단독 모드로 전환됨');
                  }}
                  className="px-3 py-1.5 rounded-lg bg-[#22e1ff] text-[#062230] font-bold"
                >
                  저장
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* YouTube bar + copyright notice + yt-dlp -U (SPEC 3.3) */}
      <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-3 flex flex-wrap items-center gap-2 text-xs">
        <input
          value={ytUrl}
          onChange={(e) => setYtUrl(e.target.value)}
          placeholder="유튜브 URL (단독 웹 모드에서는 로컬 MP4 업로드 권장 · 백엔드 연결 시 구간 수집 가능)"
          className="flex-1 min-w-[260px] px-3 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740]"
        />
        <input
          type="number"
          value={ytStart}
          onChange={(e) => setYtStart(Number(e.target.value))}
          className="w-20 px-2 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740]"
          title="시작(초)"
        />
        <span className="text-[#8f9bb3]">~</span>
        <input
          type="number"
          value={ytEnd}
          onChange={(e) => setYtEnd(Number(e.target.value))}
          className="w-20 px-2 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740]"
          title="종료(초)"
        />
        <button
          type="button"
          onClick={handleYoutube}
          className="px-3 py-1.5 rounded-lg bg-[#62d6a8] text-[#062230] font-semibold"
        >
          구간 분석
        </button>
        {backendUrl && (
          <button
            type="button"
            onClick={async () => {
              const res = await api.updateYtDlp();
              setNotice(res.ok ? 'yt-dlp 업데이트 완료' : `yt-dlp 업데이트 참고: ${res.output}`);
            }}
            className="px-2.5 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740] text-[#8f9bb3]"
          >
            yt-dlp -U
          </button>
        )}
      </div>

      {(notice || (jobStatus && jobStatus.stage !== 'done')) && (
        <div
          className={`rounded-xl px-4 py-2 text-xs flex items-center justify-between gap-3 border ${
            jobStatus?.stage === 'error'
              ? 'bg-[#ff5d8f]/10 border-[#ff5d8f]/60 text-[#ff5d8f]'
              : jobStatus?.stage === 'needs_calibration'
                ? 'bg-[#f5b942]/10 border-[#f5b942]/60 text-[#f5d58c]'
                : 'bg-[#0e1626] border-[#22e1ff]/40 text-[#c5cee0]'
          }`}
        >
          <span>
            {jobStatus && jobStatus.stage !== 'done'
              ? `[${jobStatus.stage === 'needs_calibration' ? '보정 안내' : jobStatus.stage}] ${jobStatus.message || notice || ''} `
              : notice}
          </span>
          {jobStatus?.stage === 'needs_calibration' && (
            <button
              type="button"
              onClick={() => {
                setActiveTab('calibration');
                setTimeout(() => document.getElementById('calibration-panel')?.scrollIntoView({ behavior: 'smooth' }), 50);
              }}
              className="px-2.5 py-1 rounded-lg bg-[#f5b942] text-[#1a1405] font-bold shrink-0"
            >
              보정 패널로 이동
            </button>
          )}
          {jobStatus && !['done', 'needs_calibration', 'error', 'cancelled'].includes(jobStatus.stage) && (
            <span className="text-[#22e1ff] font-mono shrink-0">{Math.round((jobStatus.progress ?? 0) * 100)}%</span>
          )}
        </div>
      )}

      {/* Timeline */}
      <TimelineEditor />

      {/* Main Split: TacticalBoard + Video/Metrics/Editors */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        <div className="lg:col-span-5">
          <TacticalBoard />
        </div>
        <div className="lg:col-span-7 flex flex-col gap-4">
          <VideoWorkspace />
          <MetricsPanel />
          <div className="flex gap-2 text-xs">
            <button
              type="button"
              onClick={() => setActiveTab('roster')}
              className={`px-3 py-1.5 rounded-lg border ${
                activeTab === 'roster' ? 'bg-[#22e1ff]/15 border-[#22e1ff] text-[#22e1ff]' : 'border-[#1b2740] text-[#8f9bb3]'
              }`}
            >
              로스터 / ID 병합
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('calibration')}
              className={`px-3 py-1.5 rounded-lg border ${
                activeTab === 'calibration' ? 'bg-[#22e1ff]/15 border-[#22e1ff] text-[#22e1ff]' : 'border-[#1b2740] text-[#8f9bb3]'
              }`}
            >
              호모그래피 보정
            </button>
          </div>
          {activeTab === 'roster' ? <RosterEditor /> : <CalibrationTool />}
        </div>
      </div>
    </div>
  );
};

export default App;
