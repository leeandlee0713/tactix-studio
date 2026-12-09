import { FolderOpen, Save, Settings, Upload, X } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { api, getSavedBackendUrl, saveBackendUrl } from './api/client';
import { discover, LOCAL_SERVER_URL, onlineServerUrl, probe, type ServerKind } from './api/serverDiscovery';
import { CalibrationTool } from './components/CalibrationTool';
import { InsightsPanel } from './components/InsightsPanel';
import { MetricsPanel } from './components/MetricsPanel';
import { RosterEditor } from './components/RosterEditor';
import { TacticalBoard } from './components/TacticalBoard';
import { TeamSetupModal } from './components/TeamSetupModal';
import { YoutubeCaptureModal } from './components/YoutubeCaptureModal';
import { parseStartFromUrl } from './engine/youtubeCapture';
import { TimelineEditor } from './components/TimelineEditor';
import { VideoWorkspace } from './components/VideoWorkspace';
import { analyzeVideoInBrowser } from './engine/browserVision';
import type { FormationName } from './engine/synthetic';
import { useProjectStore } from './store/projectStore';
import { BroadcastTimeline } from './components/BroadcastTimeline';
import { ReportViewer } from './report/ReportViewer';
import { mockBroadcastSource } from './engine/broadcastMock';
import { serverBroadcastSource } from './engine/broadcastServer';

const STAGE_LABEL: Record<string, string> = {
  queued: '대기 중',
  ingest: '영상 받는 중',
  downloading: '영상 받는 중',
  decoding: '영상 여는 중',
  shots: '화면 종류 나누는 중',
  detection: '장면 읽는 중',
  tracking: '선수 따라가는 중',
  camera: '카메라 움직임 맞추는 중',
  teams_ready: '선수 따라가는 중',
  analytics: '지표 계산 중',
  needs_calibration: '경기장 좌표 보정 필요',
  error: '오류',
  cancelled: '취소됨',
};

/** Turns server-side failures into something a person can act on. */
function friendlyJobError(raw?: string | null): string {
  const m = raw ?? '';
  if (/confirm you.?re not a bot|sign in|cookies|HTTP Error 403|429/i.test(m)) {
    return '유튜브가 이 분석 서버의 다운로드를 막았어요. 영상을 내려받아 파일로 올리면 바로 분석해요.';
  }
  if (/Video unavailable|Private video|not available/i.test(m)) return '이 유튜브 영상은 열 수 없어요 (비공개이거나 지역 제한).';
  if (/ffmpeg/i.test(m)) return '영상 변환 도구(ffmpeg)를 찾지 못했어요. 분석 서버를 다시 설치해 주세요.';
  return `분석이 멈췄어요: ${m || '알 수 없는 오류'}`;
}

function serverLabel(discovering: boolean, kind: ServerKind | null): string {
  if (kind === 'online') return '온라인 분석 서버';
  if (kind === 'local') return '내 컴퓨터 분석 서버';
  if (kind === 'custom') return '지정한 분석 서버';
  return discovering ? '분석 서버 찾는 중' : '브라우저에서 분석';
}

export const App: React.FC = () => {
  const {
    jobId,
    jobStatus,
    backendUrl,
    serverKind,
    projectState,
    setActiveServer,
    setLocalVideoUrl,
    setJobLoaded,
    loadDemoLocal,
    setJobStatus,
    setAnalysisSummary,
    serializeProjectState,
    restoreProjectState,
    setTeamPrompt,
    broadcast,
    loadBroadcast,
  } = useProjectStore();

  const [ytUrl, setYtUrl] = useState('');
  const [ytStart, setYtStart] = useState(0);
  const [ytEnd, setYtEnd] = useState(300);
  const [discovering, setDiscovering] = useState(true);
  const [notice, setNotice] = useState<{ text: string; tone?: 'warn' | 'error' } | null>(null);
  const [activeTab, setActiveTab] = useState<'roster' | 'calibration'>('roster');
  const [mainTab, setMainTab] = useState<'metrics' | 'insights'>('metrics');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [backendDraft, setBackendDraft] = useState(getSavedBackendUrl());
  const [connTestMsg, setConnTestMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ytCapture, setYtCapture] = useState<{ url: string; start: number; end: number } | null>(null);
  /** what the next upload / link is: a short clip (tactical camera) or a full TV broadcast */
  const [videoKind, setVideoKind] = useState<'clip' | 'broadcast'>('clip');
  const [broadcastJobId, setBroadcastJobId] = useState<string | null>(null);
  const lastYtRef = React.useRef<{ url: string; start: number; end: number } | null>(null);
  /** studio (video analysis) or the report viewer; #report in the address opens the viewer directly */
  const [appMode, setAppMode] = useState<'studio' | 'report'>(() => (typeof window !== 'undefined' && window.location.hash === '#report' ? 'report' : 'studio'));
  useEffect(() => {
    const onHash = () => setAppMode(window.location.hash === '#report' ? 'report' : 'studio');
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const switchMode = (m: 'studio' | 'report') => {
    setAppMode(m);
    const url = `${window.location.pathname}${window.location.search}${m === 'report' ? '#report' : ''}`;
    window.history.replaceState(null, '', url);
  };

  // Restore the last project, or open the 4-4-2 example on the first visit
  useEffect(() => {
    if (projectState) return;
    try {
      const saved = localStorage.getItem('tactix_last_project_state');
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed?.source?.dataset === 'broadcast-sample') {
          void loadBroadcast(mockBroadcastSource(), { videoUrl: null });
          setNotice({ text: '지난 작업을 다시 열었어요 (중계화면 예시 경기)' });
          return;
        }
        restoreProjectState(saved);
        if (parsed?.source?.dataset?.startsWith('demo-')) {
          setNotice({ text: `지난 작업을 다시 열었어요 (예시 경기 ${parsed.source.dataset.replace('demo-', '')})` });
          return;
        }
      }
    } catch {
      // ignore invalid storage
    }
    loadDemoLocal('4-4-2');
  }, [projectState, restoreProjectState, loadDemoLocal, loadBroadcast]);

  // Find an analysis server on load and keep looking in the background. A server that is in use
  // stays in use while it answers, so a running job never jumps to another server.
  const findServer = React.useCallback(
    async (opts: { includeLocal?: boolean } = {}) => {
      const cur = useProjectStore.getState().backendUrl;
      if (cur && !opts.includeLocal && (await probe(cur, 8000))) {
        setDiscovering(false);
        return { url: cur, kind: useProjectStore.getState().serverKind ?? ('custom' as ServerKind) };
      }
      const found = await discover(opts);
      const now = useProjectStore.getState();
      if (found) {
        if (now.backendUrl !== found.url) setActiveServer(found.url, found.kind);
      } else if (now.backendUrl) {
        setActiveServer('', null);
      }
      setDiscovering(false);
      return found;
    },
    [setActiveServer],
  );

  useEffect(() => {
    // look again every 20 s while connected or recently started, then back off to once a minute
    let misses = 0;
    let timer = 0;
    const loop = async () => {
      const found = await findServer();
      misses = found ? 0 : misses + 1;
      timer = window.setTimeout(loop, misses >= 3 ? 60000 : 20000);
    };
    loop();
    return () => window.clearTimeout(timer);
  }, [findServer]);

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
          const msg = st.message || st.error || '';
          if (lastYtRef.current && /confirm you.?re not a bot|sign in|cookies|403|429|yt-dlp|youtube/i.test(msg)) {
            // the server could not fetch the link: do it in this browser instead
            setNotice({ text: '분석 서버가 유튜브에서 영상을 받지 못해 이 브라우저에서 재생하며 분석해요.', tone: 'warn' });
            setYtCapture(lastYtRef.current);
            lastYtRef.current = null;
          } else {
            setNotice({ text: friendlyJobError(msg), tone: 'error' });
          }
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

  // Sample matches are generated in the browser, so they look the same on every computer
  const handleLoadDemo = (demoForm: FormationName) => {
    loadDemoLocal(demoForm);
    setAnalysisSummary(null);
    setNotice({ text: `샘플 경기(우리팀 ${demoForm})를 불러왔어요. 실제 영상이 아닌 연습용 움직임이에요.` });
  };

  // 90-minute broadcast sample: chunks are generated in the browser 5 minutes at a time
  const handleLoadBroadcastSample = async () => {
    await loadBroadcast(mockBroadcastSource(), { videoUrl: null });
    setAnalysisSummary(null);
    setNotice({ text: '중계화면 예시 경기(95분)를 불러왔어요. 가상 데이터이고, 화면 밖 선수는 추론 위치로 반투명하게 표시돼요.' });
  };

  // 90-minute broadcast on the analysis server: start playback as soon as the first 5 minutes are ready
  const startBroadcastJob = async (src: { file?: File; youtubeUrl?: string }) => {
    if (!useProjectStore.getState().backendUrl) {
      setNotice({
        text: '90분 중계화면 분석은 분석 서버에서 돌아가요. 내 컴퓨터에서 start_backend.bat을 실행하면 자동으로 연결돼요. 화면 구성은 샘플 불러오기의 중계화면 예시로 먼저 볼 수 있어요.',
        tone: 'warn',
      });
      return;
    }
    setNotice({ text: src.file ? '분석 서버로 중계 영상을 보내는 중 (큰 파일은 몇 분 걸려요)' : '분석 서버에 유튜브 링크를 보내는 중' });
    let res: { job_id: string };
    try {
      res = await api.analyzeBroadcast(src, { mode: 'broadcast_90m' });
    } catch (err: any) {
      setNotice({ text: friendlyJobError(String(err?.message ?? err)), tone: 'error' });
      return;
    }
    const id = res.job_id;
    setBroadcastJobId(id);
    setJobStatus({ stage: 'decoding', progress: 0.01, message: '중계 영상 분석 시작' });
    let loaded = false;
    const videoUrl = src.file ? URL.createObjectURL(src.file) : null;
    const timer = window.setInterval(async () => {
      try {
        const st = await api.broadcastStatus(id);
        const eta = st.eta_sec > 60 ? ` · 남은 시간 약 ${Math.round(st.eta_sec / 60)}분` : '';
        if (!['done', 'error', 'cancelled'].includes(st.stage)) setJobStatus({ stage: st.stage, progress: st.progress, message: `${st.message ?? ''}${eta}` });
        if (!loaded && st.chunks_ready >= 1) {
          loaded = true;
          await loadBroadcast(serverBroadcastSource(id), { videoUrl });
          setNotice({ text: '앞부분 분석이 끝나 바로 볼 수 있어요. 나머지는 분석되는 대로 이어서 열려요.' });
        }
        if (st.stage === 'done') {
          window.clearInterval(timer);
          setBroadcastJobId(null);
          setJobStatus({ stage: 'done', progress: 1, message: '분석 완료' });
          if (!loaded) await loadBroadcast(serverBroadcastSource(id), { videoUrl });
          setNotice({ text: '중계 영상 전체 분석이 끝났어요. 반투명 점선 선수는 화면 밖이라 추론한 위치예요.' });
        } else if (st.stage === 'error' || st.stage === 'cancelled') {
          window.clearInterval(timer);
          setBroadcastJobId(null);
          setJobStatus(null);
          setNotice({ text: st.stage === 'cancelled' ? '분석을 취소했어요' : friendlyJobError(st.message || st.error || ''), tone: st.stage === 'cancelled' ? undefined : 'error' });
        }
      } catch {
        // retry on the next tick
      }
    }, 3000);
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (videoKind === 'broadcast') {
      await startBroadcastJob({ file });
      return;
    }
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
    if (videoKind === 'broadcast') {
      await startBroadcastJob({ youtubeUrl: ytUrl.trim() });
      return;
    }
    if (!ytEnd || ytEnd <= ytStart) {
      setNotice({ text: '끝 시간을 시작 시간보다 뒤로 넣어 주세요.', tone: 'warn' });
      return;
    }
    if (!useProjectStore.getState().backendUrl) {
      // No server: play the link in the page and analyse the tab capture (works on any computer)
      setYtCapture({ url: ytUrl.trim(), start: ytStart, end: ytEnd });
      return;
    }
    setNotice({ text: '유튜브에서 구간을 받는 중' });
    try {
      lastYtRef.current = { url: ytUrl.trim(), start: ytStart, end: ytEnd };
      const res = await api.startYoutube(ytUrl.trim(), ytStart, ytEnd);
      useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.02 } });
    } catch (err: any) {
      setNotice({ text: '분석 서버에 보내지 못해 이 브라우저에서 재생하며 분석해요.', tone: 'warn' });
      setYtCapture({ url: ytUrl.trim(), start: ytStart, end: ytEnd });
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

        <div className="seg" role="tablist" aria-label="화면 전환">
          <button type="button" role="tab" className="seg-btn" aria-pressed={appMode === 'studio'} aria-selected={appMode === 'studio'} onClick={() => switchMode('studio')} data-testid="mode-studio">
            분석 스튜디오
          </button>
          <button type="button" role="tab" className="seg-btn" aria-pressed={appMode === 'report'} aria-selected={appMode === 'report'} onClick={() => switchMode('report')} data-testid="mode-report">
            전술 리포트 뷰어
          </button>
        </div>

        {appMode === 'studio' && (
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setBackendDraft(getSavedBackendUrl());
              setConnTestMsg(null);
              setSettingsOpen(true);
            }}
            className="inline-flex h-8 items-center gap-2 rounded-md border border-line px-2.5 text-[12px] text-ink-2 hover:text-ink"
            title="분석 서버 상태"
            data-testid="server-status"
          >
            <span className={`team-dot ${backendUrl ? 'bg-accent' : 'bg-muted'}`} />
            {serverLabel(discovering, serverKind)}
          </button>
          <select
            value=""
            onChange={(e) => {
              const f = e.target.value;
              if (f === 'broadcast') void handleLoadBroadcastSample();
              else if (f) handleLoadDemo(f as FormationName);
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
            <option value="broadcast" className="bg-card">
              중계화면 예시 (90분)
            </option>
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
        )}
      </header>

      {appMode === 'report' ? (
        <ReportViewer />
      ) : (
      <>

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
              접속하면 분석 서버를 자동으로 찾아 연결해요. 온라인 서버, 내 컴퓨터 서버 순서로 찾고, 둘 다 없으면 이 브라우저 안에서 분석해요. 유튜브 링크도 서버 없이, 사이트 안에서 재생하며 분석해요. 어느 컴퓨터에서든 같은 기능을 쓸 수 있어요.
            </p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 rounded-lg border border-line px-3 py-2.5 text-[13px]">
              <dt className="text-muted">지금</dt>
              <dd className="text-ink" data-testid="server-now">
                {serverLabel(discovering, serverKind)}
                {backendUrl && <span className="ml-2 font-mono text-[12px] text-muted">{backendUrl}</span>}
              </dd>
              <dt className="text-muted">온라인 서버</dt>
              <dd className="font-mono text-[12px] text-ink-2">{onlineServerUrl() || '설정 안 됨'}</dd>
              <dt className="text-muted">내 컴퓨터</dt>
              <dd className="font-mono text-[12px] text-ink-2">{LOCAL_SERVER_URL}</dd>
            </dl>
            <label className="flex flex-col gap-2">
              <span className="label">직접 지정할 서버 주소 (보통은 비워 두세요)</span>
              <input
                value={backendDraft}
                onChange={(e) => {
                  setBackendDraft(e.target.value);
                  setConnTestMsg(null);
                }}
                placeholder="비워 두면 자동으로 찾아요"
                className="field"
              />
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={async () => {
                  setConnTestMsg('분석 서버를 찾는 중');
                  const found = await findServer({ includeLocal: true });
                  setConnTestMsg(found ? `연결했어요 (${serverLabel(false, found.kind)})` : '연결되는 서버가 없어 브라우저에서 분석해요');
                }}
                className="btn-secondary btn-sm"
              >
                다시 찾기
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
              내 컴퓨터 서버는 더 큰 영상(90분 경기)에 좋아요. 저장소의 <span className="font-mono">scripts\start_backend.bat</span>을 두 번 클릭하면 켜지고, 이 사이트가 알아서 찾아요.
            </p>
            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => {
                  localStorage.removeItem('tactix_last_project_state');
                  setSettingsOpen(false);
                  setNotice({ text: '저장된 작업을 지웠어요' });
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
                  onClick={async () => {
                    saveBackendUrl(backendDraft);
                    setSettingsOpen(false);
                    setDiscovering(true);
                    const found = await findServer({ includeLocal: true });
                    setNotice({ text: found ? `분석 서버에 연결했어요 (${serverLabel(false, found.kind)})` : '연결되는 서버가 없어 브라우저에서 분석해요' });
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
        <div className="seg" role="group" aria-label="영상 종류" title="올릴 영상이나 링크가 어떤 영상인지 골라 주세요">
          <button type="button" className="seg-btn" aria-pressed={videoKind === 'clip'} onClick={() => setVideoKind('clip')} data-testid="kind-clip">
            짧은 클립·전술캠
          </button>
          <button type="button" className="seg-btn" aria-pressed={videoKind === 'broadcast'} onClick={() => setVideoKind('broadcast')} data-testid="kind-broadcast">
            90분 중계화면
          </button>
        </div>
        <span className="pl-1 text-[13px] text-ink-2">유튜브 링크로 분석</span>
        <input
          value={ytUrl}
          onChange={(e) => {
            setYtUrl(e.target.value);
            // a link copied at a moment (t=1m30s) starts the segment there
            const t0 = parseStartFromUrl(e.target.value);
            if (t0 !== null && ytStart === 0) {
              setYtStart(t0);
              setYtEnd(t0 + 300);
            }
          }}
          placeholder="https://youtu.be/…"
          className="field h-8 min-w-[220px] flex-1"
          aria-label="유튜브 링크"
        />
{videoKind === 'clip' && (
          <>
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
          </>
        )}
        <button type="button" onClick={handleYoutube} className="btn-secondary btn-sm">
          {videoKind === 'clip' ? '이 구간 분석' : '경기 전체 분석'}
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
              {broadcastJobId && (
                <button type="button" className="btn-ghost btn-sm" onClick={() => api.cancelJob(broadcastJobId).catch(() => undefined)}>
                  분석 취소
                </button>
              )}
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
          {broadcast && <BroadcastTimeline />}
        </div>
        <div className="lg:col-span-5">
          <TacticalBoard />
        </div>
      </div>

      <TeamSetupModal />

      {ytCapture && (
        <YoutubeCaptureModal
          url={ytCapture.url}
          startSec={ytCapture.start}
          endSec={ytCapture.end}
          onClose={() => {
            setYtCapture(null);
            setJobStatus(null);
          }}
          onProgress={(p) => setJobStatus(p ? { stage: p.stage, progress: p.progress, message: p.message } : null)}
          onDone={(res) => {
            setYtCapture(null);
            setLocalVideoUrl(res.videoUrl, res.videoTimeScale);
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
            setNotice({ text: '유튜브 구간 분석이 끝났어요. 영상 위 선과 점이 실제 선수와 맞는지 확인해 보세요.' });
          }}
        />
      )}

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
      </>
      )}
    </div>
  );
};

export default App;
