import { FolderOpen, Save, Settings, Upload, X } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { api } from './api/client';
import { CalibrationTool } from './components/CalibrationTool';
import { InsightsPanel } from './components/InsightsPanel';
import { MetricsPanel } from './components/MetricsPanel';
import { RosterEditor } from './components/RosterEditor';
import { TacticalBoard } from './components/TacticalBoard';
import { TeamSetupModal } from './components/TeamSetupModal';
import { TimelineEditor } from './components/TimelineEditor';
import { VideoWorkspace } from './components/VideoWorkspace';
import { analyzeVideoInBrowser } from './engine/browserVision';
import type { FormationName } from './engine/synthetic';
import { useProjectStore } from './store/projectStore';

const STAGE_LABEL: Record<string, string> = {
  queued: '대기 중',
  ingest: '영상 받는 중',
  downloading: '영상 받는 중',
  decoding: '영상 여는 중',
  detection: '장면 읽는 중',
  tracking: '선수 따라가는 중',
  camera: '카메라 움직임 맞추는 중',
  teams_ready: '선수 따라가는 중',
  analytics: '지표 계산 중',
  needs_calibration: '경기장 좌표 보정 필요',
  error: '오류',
  cancelled: '취소됨',
};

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
    setAnalysisSummary,
    serializeProjectState,
    restoreProjectState,
    setTeamPrompt,
  } = useProjectStore();

  const [ytUrl, setYtUrl] = useState('');
  const [ytStart, setYtStart] = useState(0);
  const [ytEnd, setYtEnd] = useState(300);
  const [serverDown, setServerDown] = useState(false);
  const [notice, setNotice] = useState<{ text: string; tone?: 'warn' | 'error' } | null>(null);
  const [activeTab, setActiveTab] = useState<'roster' | 'calibration'>('roster');
  const [mainTab, setMainTab] = useState<'metrics' | 'insights'>('metrics');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [backendDraft, setBackendDraft] = useState(backendUrl);
  const [connTestMsg, setConnTestMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Restore the last project, or open the 4-4-2 example on the first visit
  useEffect(() => {
    if (projectState) return;
    try {
      const saved = localStorage.getItem('tactix_last_project_state');
      if (saved) {
        const parsed = restoreProjectState(saved);
        if (parsed?.source?.dataset?.startsWith('demo-')) {
          setNotice({ text: `지난 작업을 다시 열었어요 (예시 경기 ${parsed.source.dataset.replace('demo-', '')})` });
          return;
        }
      }
    } catch {
      // ignore invalid storage
    }
    loadDemoLocal('4-4-2');
  }, [projectState, restoreProjectState, loadDemoLocal]);

  // The server badge only appears when something is wrong
  useEffect(() => {
    if (!backendUrl) {
      setServerDown(false);
      return;
    }
    let alive = true;
    const check = async () => {
      try {
        await api.health();
        if (alive) setServerDown(false);
      } catch {
        if (alive) setServerDown(true);
      }
    };
    check();
    const timer = window.setInterval(check, 15000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [backendUrl]);

  /** Ask which shirt colour is our team, once, as soon as the server knows the two colours. */
  const askedTeamsRef = React.useRef<string | null>(null);
  const askTeamsFromServer = async (jid: string) => {
    if (askedTeamsRef.current === jid) return;
    try {
      const pv = await api.previewTeams(jid);
      if (pv.ready && !pv.confirmed && pv.teams.length === 2) {
        askedTeamsRef.current = jid;
        setTeamPrompt({ source: 'server', teams: pv.teams });
      }
    } catch {
      // older server without the endpoint
    }
  };

  // Server job: WebSocket updates with HTTP polling as a fallback
  useEffect(() => {
    if (!backendUrl || !jobId || !jobStatus || ['done', 'needs_calibration', 'error', 'cancelled'].includes(jobStatus.stage)) return;
    let closed = false;
    const onFinished = async (stage: string) => {
      if (closed) return;
      const res = await api.getResult(jobId);
      const tr = await api.getTracks(jobId);
      setJobLoaded(jobId, res.metrics, res.project_state, tr.tracks);
      setJobStatus(res.job);
      if (res.project_state?.team_setup && !res.project_state.team_setup.confirmed) askTeamsFromServer(jobId);
      if (stage === 'needs_calibration') {
        setActiveTab('calibration');
        setNotice({ text: '분석은 끝났지만 경기장 선이 잘 안 보이는 구간이 있어요. 경기장 좌표 보정 (화면 맞춤) 탭에서 4곳을 찍으면 정확해져요.', tone: 'warn' });
      } else {
        setNotice({ text: '영상 분석이 끝났어요' });
      }
    };

    const wsBase = backendUrl.replace(/^http/i, 'ws');
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${wsBase}/ws/jobs/${jobId}`);
      ws.onmessage = async (ev) => {
        const msg = JSON.parse(ev.data);
        setJobStatus(msg);
        if (msg.stage === 'teams_ready') askTeamsFromServer(jobId);
        if (msg.stage === 'done' || msg.stage === 'needs_calibration') await onFinished(msg.stage);
      };
    } catch {
      // polling below
    }

    const timer = window.setInterval(async () => {
      try {
        const st = await api.getJob(jobId);
        setJobStatus(st);
        if (st.stage === 'teams_ready') askTeamsFromServer(jobId);
        if (st.stage === 'done' || st.stage === 'needs_calibration') {
          window.clearInterval(timer);
          await onFinished(st.stage);
        } else if (st.stage === 'error' || st.stage === 'cancelled') {
          window.clearInterval(timer);
          setNotice({ text: `분석이 멈췄어요: ${st.message || st.error || '알 수 없는 오류'}`, tone: 'error' });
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

  const handleLoadDemo = async (demoForm: FormationName) => {
    if (backendUrl) {
      setNotice({ text: '분석 서버에서 예시 경기를 불러오는 중' });
      try {
        const res = await api.loadDemo(demoForm, 60);
        const full = await api.getResult(res.job_id);
        const tr = await api.getTracks(res.job_id);
        setJobLoaded(res.job_id, full.metrics, full.project_state, tr.tracks);
        setJobStatus(full.job);
        setNotice({ text: `예시 경기 ${demoForm}를 불러왔어요` });
        return;
      } catch (err: any) {
        setNotice({ text: `분석 서버에 연결하지 못해 이 브라우저에서 불러왔어요 (${err.message})`, tone: 'warn' });
      }
    }
    loadDemoLocal(demoForm);
    setAnalysisSummary(null);
    if (!backendUrl) setNotice({ text: `샘플 경기(우리팀 ${demoForm})를 불러왔어요. 실제 영상이 아닌 연습용 움직임이에요.` });
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (backendUrl) {
      setNotice({ text: '분석 서버로 영상을 보내는 중' });
      try {
        const res = await api.uploadVideo(file);
        useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.05 } });
        setNotice({ text: '분석 서버가 영상을 분석하고 있어요' });
        return;
      } catch (err: any) {
        setNotice({ text: `분석 서버로 보내지 못해 이 브라우저에서 분석해요 (${err.message})`, tone: 'warn' });
      }
    }
    setBusy(true);
    setNotice({ text: `${file.name} 분석 중. 1분 영상이면 30초쯤 걸려요.` });
    try {
      const res = await analyzeVideoInBrowser(file, (p) => {
        setJobStatus({ stage: p.stage, progress: p.progress, message: p.message });
      });
      setLocalVideoUrl(res.videoUrl);
      setJobLoaded(null, res.metrics, res.projectState, res.tracks, res.frames);
      setAnalysisSummary(res.summary);
      const pal = res.projectState?.team_setup?.palette;
      if (pal?.team_a && pal?.team_b) {
        setTeamPrompt({
          source: 'browser',
          teams: [
            { key: 'team_a', hex: pal.team_a.hex, share: pal.team_a.share },
            { key: 'team_b', hex: pal.team_b.hex, share: pal.team_b.share },
          ],
        });
      }
      const { usableRatio, touchlineRatio } = res.summary;
      if (usableRatio < 0.4) {
        setNotice({
          text: '중계 화면(경기장을 넓게 비춘 장면)이 적어 분석한 장면이 많지 않아요. 클로즈업과 리플레이는 자동으로 뺐어요.',
          tone: 'warn',
        });
      } else if (touchlineRatio < 0.5) {
        setActiveTab('calibration');
        setNotice({
          text: '경기장 먼 쪽 터치라인이 화면에 잘 안 보여 위치가 어긋날 수 있어요. 경기장 좌표 보정 (화면 맞춤) 탭에서 4곳을 찍어 주세요.',
          tone: 'warn',
        });
      } else {
        setNotice({ text: `${file.name} 분석이 끝났어요. 영상 위 선과 점이 실제 선수와 맞는지 확인해 보세요.` });
      }
    } catch (err: any) {
      setNotice({ text: `영상을 분석하지 못했어요: ${err.message}`, tone: 'error' });
      setJobStatus(null);
    } finally {
      setBusy(false);
    }
  };

  const handleYoutube = async () => {
    if (!ytUrl.trim()) return;
    if (!backendUrl) {
      setNotice({
        text: '유튜브 링크 분석은 내 컴퓨터에서 분석 서버를 켰을 때만 돼요. 지금은 영상 파일을 직접 올려 주세요.',
        tone: 'warn',
      });
      return;
    }
    setNotice({ text: '유튜브에서 구간을 받는 중' });
    try {
      const res = await api.startYoutube(ytUrl.trim(), ytStart, ytEnd);
      useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.02 } });
    } catch (err: any) {
      setNotice({ text: `유튜브 영상을 받지 못했어요: ${err.message}`, tone: 'error' });
    }
  };

  const handleExportProjectJson = () => {
    const json = serializeProjectState();
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `tactix_${projectState?.project_id ?? 'project'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleImportProjectJson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const text = await file.text();
    const parsed = restoreProjectState(text);
    if (backendUrl) {
      try {
        await api.importProjectState(parsed);
      } catch {
        // server offline is fine
      }
    }
    setNotice({ text: '작업 파일을 열었어요' });
  };

  const running = jobStatus && !['done', 'needs_calibration', 'error', 'cancelled'].includes(jobStatus.stage);
  const progressPct = Math.round((jobStatus?.progress ?? 0) * 100);

  return (
    <div className="mx-auto flex min-h-screen max-w-[1520px] flex-col gap-4 px-4 pb-12 md:px-8">
      <header className="flex flex-wrap items-center justify-between gap-4 pb-2 pt-6">
        <div className="flex items-center gap-3">
          <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
            <rect x="1" y="4" width="26" height="20" rx="3" fill="none" stroke="#ededed" strokeWidth="1.5" />
            <line x1="14" y1="4" x2="14" y2="24" stroke="#ededed" strokeWidth="1.5" />
            <circle cx="14" cy="14" r="3.5" fill="none" stroke="#ededed" strokeWidth="1.5" />
            <circle cx="20" cy="10" r="1.8" fill="#62d6a8" />
          </svg>
          <div>
            <h1 className="text-[17px] font-semibold leading-tight text-ink">TactiX Studio</h1>
            <p className="text-[13px] leading-tight text-ink-2">중계 영상 속 선수 위치를 전술판으로 옮겨 보는 분석 도구</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {serverDown && (
            <button
              type="button"
              onClick={() => {
                setBackendDraft(backendUrl);
                setConnTestMsg(null);
                setSettingsOpen(true);
              }}
              className="inline-flex h-8 items-center gap-2 rounded-md border border-danger/40 px-2.5 text-[12px] text-[#ff8a8e]"
              title="분석 서버 설정 열기"
            >
              <span className="team-dot bg-danger" />
              분석 서버 연결 안 됨
            </button>
          )}
          <select
            value=""
            onChange={(e) => {
              const f = e.target.value as FormationName;
              if (f) handleLoadDemo(f);
            }}
            className="h-8 rounded-md border border-line bg-transparent px-2 text-[13px] text-ink-2 focus:outline-none focus-visible:border-[rgba(237,237,237,0.3)]"
            aria-label="샘플 불러오기"
          >
            <option value="" className="bg-card">
              샘플 불러오기
            </option>
            {(['4-4-2', '4-3-3', '4-2-3-1', '3-5-2'] as FormationName[]).map((f) => (
              <option key={f} value={f} className="bg-card">
                샘플 경기 (우리팀 {f})
              </option>
            ))}
          </select>
          <button type="button" onClick={handleExportProjectJson} disabled={!projectState} className="icon-btn" title="작업 저장 (파일로 내려받기)" aria-label="작업 저장">
            <Save size={18} strokeWidth={1.5} />
          </button>
          <label className="icon-btn cursor-pointer" title="저장한 작업 열기" aria-label="저장한 작업 열기">
            <FolderOpen size={18} strokeWidth={1.5} />
            <input type="file" accept=".json" onChange={handleImportProjectJson} className="hidden" />
          </label>
          <button
            type="button"
            onClick={() => {
              setBackendDraft(backendUrl);
              setConnTestMsg(null);
              setSettingsOpen(true);
            }}
            className="icon-btn"
            title="분석 서버 설정"
            aria-label="분석 서버 설정"
          >
            <Settings size={18} strokeWidth={1.5} />
          </button>
          <label className={`btn-primary ml-1 cursor-pointer ${busy ? 'pointer-events-none opacity-60' : ''}`}>
            <Upload size={16} strokeWidth={1.5} />
            영상 올리기
            <input type="file" accept=".mp4,.mov,.mkv,.avi,.webm,video/*" onChange={handleUpload} className="hidden" disabled={busy} />
          </label>
        </div>
      </header>

      {settingsOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true" aria-label="분석 서버 설정">
          <div className="flex w-full max-w-md flex-col gap-4 rounded-2xl border border-line bg-card p-6">
            <div className="flex items-center justify-between">
              <h2 className="panel-title">분석 서버 연결</h2>
              <button type="button" onClick={() => setSettingsOpen(false)} className="icon-btn" aria-label="닫기">
                <X size={18} strokeWidth={1.5} />
              </button>
            </div>
            <p className="text-[13px] leading-relaxed text-ink-2">
              비워 두면 지금 이 브라우저 안에서 바로 분석해요. 설치할 것은 없어요. 유튜브 링크 분석이나 90분 전체 경기처럼 큰 작업은 내 컴퓨터에서 분석 서버를 켠 뒤 주소를 넣어 주세요.
            </p>
            <label className="flex flex-col gap-2">
              <span className="label">분석 서버 주소</span>
              <input
                value={backendDraft}
                onChange={(e) => {
                  setBackendDraft(e.target.value);
                  setConnTestMsg(null);
                }}
                placeholder="예: http://127.0.0.1:8000"
                className="field"
              />
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setBackendDraft('http://127.0.0.1:8000');
                  setConnTestMsg(null);
                }}
                className="btn-ghost btn-sm"
              >
                내 컴퓨터 주소 넣기
              </button>
              <button
                type="button"
                onClick={async () => {
                  const target = backendDraft.trim().replace(/\/+$/, '');
                  if (!target) {
                    setConnTestMsg('주소가 비어 있어 브라우저에서 분석해요');
                    return;
                  }
                  setConnTestMsg('연결 확인 중');
                  try {
                    const r = await fetch(`${target}/health`);
                    if (!r.ok) throw new Error(`HTTP ${r.status}`);
                    setConnTestMsg('연결됐어요. 저장을 누르면 적용돼요.');
                  } catch (err: any) {
                    setConnTestMsg(`연결하지 못했어요 (${err.message}). 분석 서버 창이 켜져 있는지 확인해 주세요.`);
                  }
                }}
                className="btn-secondary btn-sm"
              >
                연결 확인
              </button>
            </div>
            {connTestMsg && <p className="text-[13px] text-ink-2">{connTestMsg}</p>}
            {backendUrl && (
              <div className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2.5">
                <span className="text-[13px] text-ink-2">유튜브 링크가 안 받아질 때</span>
                <button
                  type="button"
                  onClick={async () => {
                    setConnTestMsg('유튜브 추출기를 업데이트하는 중');
                    try {
                      const res = await api.updateYtDlp();
                      setConnTestMsg(res.ok ? '유튜브 추출기를 최신으로 바꿨어요' : `업데이트 결과: ${res.output}`);
                    } catch (err: any) {
                      setConnTestMsg(`업데이트하지 못했어요 (${err.message})`);
                    }
                  }}
                  className="btn-secondary btn-sm"
                >
                  유튜브 추출기 업데이트
                </button>
              </div>
            )}
            <p className="text-[12px] leading-relaxed text-muted">
              분석 서버 켜는 법: 저장소의 <span className="font-mono">scripts\start_backend.bat</span>을 두 번 클릭하면 처음 한 번 필요한 설치까지 자동으로 하고 켜져요.
            </p>
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => {
                  localStorage.removeItem('tactix_last_project_state');
                  setBackendUrl('');
                  setBackendDraft('');
                  setSettingsOpen(false);
                  setNotice({ text: '저장된 작업을 지우고 브라우저 분석으로 돌아왔어요' });
                }}
                className="btn-ghost text-danger hover:text-danger"
              >
                저장된 작업 지우기
              </button>
              <div className="flex gap-2">
                <button type="button" onClick={() => setSettingsOpen(false)} className="btn-ghost">
                  취소
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBackendUrl(backendDraft);
                    setSettingsOpen(false);
                    setNotice({ text: backendDraft.trim() ? `분석 서버에 연결했어요 (${backendDraft.trim()})` : '브라우저에서 분석해요' });
                  }}
                  className="btn-primary"
                >
                  저장
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line px-3 py-2">
        <span className="pl-1 text-[13px] text-ink-2">유튜브 링크로 분석</span>
        <input
          value={ytUrl}
          onChange={(e) => setYtUrl(e.target.value)}
          placeholder={backendUrl ? 'https://youtu.be/…' : '분석 서버를 켜면 쓸 수 있어요 (설정)'}
          className="field h-8 min-w-[220px] flex-1"
          aria-label="유튜브 링크"
        />
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          시작
          <input type="number" min={0} value={ytStart} onChange={(e) => setYtStart(Number(e.target.value))} className="field h-8 w-20 tabular-nums" aria-label="시작 초" />
          초
        </label>
        <label className="flex items-center gap-1.5 text-[12px] text-muted">
          끝
          <input type="number" min={0} value={ytEnd} onChange={(e) => setYtEnd(Number(e.target.value))} className="field h-8 w-20 tabular-nums" aria-label="끝 초" />
          초
        </label>
        <button type="button" onClick={handleYoutube} className="btn-secondary btn-sm">
          이 구간 분석
        </button>
      </div>

      {(notice || running) && (
        <div
          className={`flex items-center justify-between gap-4 rounded-xl border px-4 py-2.5 text-[13px] ${
            notice?.tone === 'error'
              ? 'border-danger/40 text-[#ff8a8e]'
              : notice?.tone === 'warn'
              ? 'border-[#e5b84d]/40 text-[#f0cf7a]'
              : 'border-line text-ink-2'
          }`}
          role="status"
        >
          <span>
            {running ? `${STAGE_LABEL[jobStatus.stage] ?? '분석 중'} · ${jobStatus.message ?? ''}` : notice?.text}
          </span>
          {running ? (
            <span className="flex items-center gap-3">
              <span className="h-1 w-32 overflow-hidden rounded-full bg-raised">
                <span className="block h-1 rounded-full bg-accent transition-[width] duration-300 ease-out" style={{ width: `${progressPct}%` }} />
              </span>
              <span className="w-9 text-right tabular-nums text-ink">{progressPct}%</span>
            </span>
          ) : (
            <button type="button" onClick={() => setNotice(null)} className="icon-btn h-6 w-6" aria-label="알림 닫기">
              <X size={16} strokeWidth={1.5} />
            </button>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
        <div className="flex flex-col gap-4 lg:col-span-7">
          <VideoWorkspace />
          <TimelineEditor />
        </div>
        <div className="lg:col-span-5">
          <TacticalBoard />
        </div>
      </div>

      <TeamSetupModal />

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
        <div className="flex flex-col gap-3 lg:col-span-7">
          <div className="seg self-start" role="tablist" aria-label="분석 보기">
            <button type="button" role="tab" aria-selected={mainTab === 'metrics'} aria-pressed={mainTab === 'metrics'} onClick={() => setMainTab('metrics')} className="seg-btn">
              지표
            </button>
            <button type="button" role="tab" aria-selected={mainTab === 'insights'} aria-pressed={mainTab === 'insights'} onClick={() => setMainTab('insights')} className="seg-btn">
              분석 인사이트
            </button>
          </div>
          {mainTab === 'metrics' ? <MetricsPanel /> : <InsightsPanel />}
        </div>
        <section className="panel flex flex-col gap-4 p-4 lg:col-span-5">
          <div className="seg self-start" role="tablist">
            <button type="button" role="tab" aria-pressed={activeTab === 'roster'} aria-selected={activeTab === 'roster'} onClick={() => setActiveTab('roster')} className="seg-btn">
              선수 목록
            </button>
            <button
              type="button"
              role="tab"
              aria-pressed={activeTab === 'calibration'}
              aria-selected={activeTab === 'calibration'}
              onClick={() => setActiveTab('calibration')}
              className="seg-btn"
            >
              경기장 좌표 보정 (화면 맞춤)
            </button>
          </div>
          {activeTab === 'roster' ? <RosterEditor /> : <CalibrationTool />}
        </section>
      </div>
    </div>
  );
};

export default App;
