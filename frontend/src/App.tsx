import React, { useEffect, useState } from 'react';
import { api } from './api/client';
import { CalibrationTool } from './components/CalibrationTool';
import { MetricsPanel } from './components/MetricsPanel';
import { RosterEditor } from './components/RosterEditor';
import { TacticalBoard } from './components/TacticalBoard';
import { TimelineEditor } from './components/TimelineEditor';
import { VideoWorkspace } from './components/VideoWorkspace';
import { useProjectStore } from './store/projectStore';

export const App: React.FC = () => {
  const { jobId, jobStatus, projectState, setJobLoaded, setJobStatus, serializeProjectState, restoreProjectState } =
    useProjectStore();

  const [ytUrl, setYtUrl] = useState('');
  const [ytStart, setYtStart] = useState(0);
  const [ytEnd, setYtEnd] = useState(300);
  const [demoForm, setDemoForm] = useState('4-4-2');
  const [notice, setNotice] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'roster' | 'calibration'>('roster');

  // WebSocket progress subscription when a job is running
  useEffect(() => {
    if (!jobId || !jobStatus || ['done', 'error', 'cancelled'].includes(jobStatus.stage)) return;
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/jobs/${jobId}`);
    ws.onmessage = async (ev) => {
      const msg = JSON.parse(ev.data);
      setJobStatus(msg);
      if (msg.stage === 'done' || msg.stage === 'needs_calibration') {
        const res = await api.getResult(jobId);
        const tr = await api.getTracks(jobId);
        setJobLoaded(jobId, res.metrics, res.project_state, tr.tracks);
      }
    };
    return () => ws.close();
  }, [jobId, jobStatus?.stage, setJobLoaded, setJobStatus]);

  const handleLoadDemo = async () => {
    setNotice('합성 데이터 데모 불러오는 중...');
    try {
      const res = await api.loadDemo(demoForm, 30);
      const full = await api.getResult(res.job_id);
      const tr = await api.getTracks(res.job_id);
      setJobLoaded(res.job_id, full.metrics, full.project_state, tr.tracks);
      setJobStatus(full.job);
      setNotice(`데모 (${demoForm}) 로드 완료`);
    } catch (err: any) {
      setNotice(`데모 로드 실패: ${err.message}`);
    }
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setNotice('영상 업로드 및 분석 시작 중...');
    try {
      const res = await api.uploadVideo(file);
      useProjectStore.setState({ jobId: res.job_id, jobStatus: { stage: res.stage, progress: 0.05 } });
      setNotice(`잡 시작됨 (${res.job_id})`);
    } catch (err: any) {
      setNotice(`업로드 실패: ${err.message}`);
    }
  };

  const handleYoutube = async () => {
    if (!ytUrl.trim()) return;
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
    try {
      await api.importProjectState(parsed);
      setNotice(`프로젝트 복원됨 (${parsed.project_id})`);
    } catch (err: any) {
      setNotice(`로컬 상태 복원됨 (서버 동기화 참고: ${err.message})`);
    }
  };

  return (
    <div className="min-h-screen p-4 md:p-6 max-w-[1440px] mx-auto flex flex-col gap-4">
      {/* Header */}
      <header className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[11px] tracking-[0.25em] text-[#62d6a8] font-semibold">TACTIX STUDIO · v2.2</div>
          <h1 className="text-xl font-bold text-[#f3f6fb]">AI 축구 영상 전술분석 &amp; 2D 작전판</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            value={demoForm}
            onChange={(e) => setDemoForm(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg bg-[#0e1626] border border-[#1b2740]"
          >
            {['4-4-2', '4-3-3', '4-2-3-1', '3-5-2'].map((f) => (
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
        </div>
      </header>

      {/* YouTube bar + copyright notice + yt-dlp -U (SPEC 3.3) */}
      <div className="bg-[#0a101c] border border-[#1b2740] rounded-2xl p-3 flex flex-wrap items-center gap-2 text-xs">
        <input
          value={ytUrl}
          onChange={(e) => setYtUrl(e.target.value)}
          placeholder="유튜브 URL (개인 전술 분석 용도 — 저작권·약관 준수 책임은 사용자에게 있습니다)"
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
      </div>

      {(notice || (jobStatus && jobStatus.stage !== 'done')) && (
        <div className="bg-[#0e1626] border border-[#22e1ff]/40 rounded-xl px-4 py-2 text-xs flex items-center justify-between">
          <span className="text-[#c5cee0]">{notice || `${jobStatus?.stage}: ${jobStatus?.message ?? ''}`}</span>
          {jobStatus && jobStatus.stage !== 'done' && (
            <span className="text-[#22e1ff] font-mono">{Math.round((jobStatus.progress ?? 0) * 100)}%</span>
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
