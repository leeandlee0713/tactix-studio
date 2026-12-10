"""Durable, single-half jobs. No provider fallback or retry without a user decision."""
from __future__ import annotations
import asyncio
import json
import os
import sqlite3
import signal
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from pydantic import BaseModel, Field, model_validator

Provider = Literal['gpt', 'gemini', 'claude', 'codex', 'antigravity']
DEFAULTS = {
    'version': 'half-v1', 'third_reference': 'ball', 'zone_layout': '6x3-column-major',
    'stationary_max_speed_mps': 0.3, 'stationary_min_seconds': 1.0,
    'movement_direction': 'dominant_axis_diagonal_separate_30_to_60_deg',
    'movement_unit': 'pass_or_continuous_carry', 'min_pattern_occurrences': 3,
    'spacing': 'observed_pairs_time_weighted', 'height': 'outfield_median_x_with_gk_separate',
    'transition_end': 'settled_structure', 'pitch_dimensions': 'verified_only',
    'exclude': ['stoppage', 'advertisement', 'break', 'replay', 'unknown'],
}

class Source(BaseModel):
    kind: Literal['youtube', 'upload']
    reference: str
    phase: Literal['attack', 'attack_defense', 'defense', 'defense_attack'] | None = None
    third: Literal['first', 'middle', 'final'] | None = None
    start_sec: float = Field(ge=0, allow_inf_nan=False)
    end_sec: float = Field(gt=0, allow_inf_nan=False)
    @model_validator(mode='after')
    def valid(self):
        if self.end_sec <= self.start_sec:
            raise ValueError('종료 시각은 시작 시각보다 커야 합니다.')
        if self.kind == 'youtube':
            u = urlparse(self.reference)
            if u.scheme != 'https' or u.hostname not in {'youtube.com', 'www.youtube.com', 'youtu.be', 'm.youtube.com'} or u.username:
                raise ValueError('HTTPS YouTube URL을 입력하세요.')
        elif not (len(self.reference) == 36 and str(uuid.UUID(self.reference)) == self.reference):
            raise ValueError('등록된 영상 ID가 필요합니다.')
        return self

class NewJob(BaseModel):
    match: str = Field(min_length=1, max_length=200)
    team: str = Field(min_length=1, max_length=100)
    half: Literal['first', 'second']
    added_seconds: int = Field(ge=0, le=1800)
    boundaries_confirmed: Literal[True]
    camera: Literal['tactical', 'broadcast']
    provider: Provider
    source_mode: Literal['single', 'clips'] = 'single'
    sources: list[Source] = Field(min_length=1, max_length=100)
    instructions: str = Field(default='', max_length=10000)
    @model_validator(mode='after')
    def half_only(self):
        duration = sum(s.end_sec-s.start_sec for s in self.sources)
        if duration > 2700 + self.added_seconds:
            raise ValueError('선택한 한 하프(45분+추가시간)를 초과합니다.')
        if self.source_mode == 'single' and len(self.sources) != 1:
            raise ValueError('단일 영상 모드에는 하나의 영상만 허용됩니다.')
        if self.source_mode == 'clips' and any(not s.phase or not s.third for s in self.sources):
            raise ValueError('모든 클립의 국면과 서드를 지정하세요.')
        return self

class Decision(BaseModel):
    revision: int
    action: Literal['keep', 'switch', 'cancel']
    provider: Provider | None = None
    approved: Literal[True]

class Conflict(Exception):
    pass

class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT, revision INTEGER, body TEXT)')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active ON jobs((1)) WHERE status IN ('running','awaiting_approval')")
    def connect(self):
        db = sqlite3.connect(self.root / 'jobs.sqlite', timeout=10)
        db.row_factory = sqlite3.Row
        return db
    def get(self, id):
        with self.connect() as db:
            row = db.execute('SELECT body FROM jobs WHERE id=?', (id,)).fetchone()
            if row is None: raise KeyError(id)
            return json.loads(row[0])
    def list(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT body FROM jobs ORDER BY rowid DESC LIMIT 50')]
    def save(self, db, job):
        db.execute('UPDATE jobs SET status=?,revision=?,body=? WHERE id=?', (job['status'], job['revision'], json.dumps(job), job['id']))
    def create(self, req: NewJob):
        for s in req.sources:
            if s.kind == 'upload' and not (self.root / 'uploads' / s.reference).is_file():
                raise ValueError('업로드한 영상을 찾을 수 없습니다.')
        j = dict(id=str(uuid.uuid4()), status='running', revision=1, provider=req.provider,
                 config=req.model_dump(), rules=DEFAULTS.copy(), checkpoint={'completed_sources': []},
                 result=None, reason=None, history=[{'event':'started','at':time.time(),'provider':req.provider}])
        with self.connect() as db:
            try: db.execute('INSERT INTO jobs VALUES (?,?,?,?)', (j['id'],j['status'],1,json.dumps(j)))
            except sqlite3.IntegrityError: raise Conflict('진행 또는 승인 대기 중인 작업이 있습니다. 먼저 완료하거나 취소하세요.')
        return j
    def mutate(self, id, fn):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM jobs WHERE id=?', (id,)).fetchone()
            if row is None: raise KeyError(id)
            j=json.loads(row[0]); fn(j); self.save(db,j)
            return j
    def decide(self, id, decision):
        def apply(j):
            if j['revision'] != decision.revision or j['status'] != 'awaiting_approval':
                raise Conflict('이미 처리되었거나 승인 대기 상태가 아닙니다. 새로고침하세요.')
            if decision.action == 'switch':
                if not decision.provider or decision.provider == j['provider']:
                    raise ValueError('인계할 다른 AI를 선택하세요.')
                j['provider'] = decision.provider
            elif decision.provider is not None:
                raise ValueError('현재 AI 유지 시 모델을 변경할 수 없습니다.')
            j['revision'] += 1
            j['status'] = 'cancelled' if decision.action == 'cancel' else 'running'
            j['reason'] = None
            j['history'].append({'event':decision.action,'provider':j['provider'],'at':time.time()})
        return self.mutate(id,apply)
    def update_run(self, id, revision, **fields):
        def apply(j):
            if j['revision'] != revision or j['status'] != 'running': raise Conflict('오래된 실행 결과')
            j.update(fields)
        return self.mutate(id,apply)
    def recover(self):
        for j in self.list():
            if j['status']=='running':
                self.update_run(j['id'],j['revision'],status='awaiting_approval',reason='서버가 재시작되었습니다. 재개 승인이 필요합니다.')

async def execute(store: Store, id: str):
    j=store.get(id); revision=j['revision']; proc=None
    try:
        commands=json.loads(os.getenv('TACTIX_PROVIDER_COMMANDS','{}'))
        command=commands.get(j['provider'])
        if not command and j['provider'] in {'gpt','gemini','claude','codex'}:
            from app.orchestration.vision import analyze
            await analyze(store,j)
            return
        if not command:
            raise ValueError('선택한 AI 실행 연결이 설정되지 않았습니다. 연결 후 현재 AI 유지 또는 다른 AI를 선택하세요.')
        if not isinstance(command,list) or not command or not all(isinstance(x,str) for x in command):
            raise ValueError('AI 명령은 서버 설정의 인자 배열이어야 합니다.')
        directory=store.root / id; directory.mkdir(exist_ok=True)
        envelope={**j, 'schema':'tactix.handoff/1', 'requirements':[
            'Analyze ONLY supplied source ranges of the selected half.',
            'Respect exclusions and distinguish observed, inferred and unknown.',
            'Require >=3 distinct occurrences for a pattern; never count replays.',
            'Do not fabricate coordinates or metrics; report missing coverage.',
            'Preserve checkpoints. Output JSONL checkpoint events and one complete event.',
        ]}
        for source in envelope['config']['sources']:
            if source['kind']=='upload': source['local_path']=str((store.root/'uploads'/source['reference']).resolve())
        path=directory / f'handoff-{revision}.json'
        path.write_text(json.dumps(envelope,ensure_ascii=False),encoding='utf-8')
        # Executable/arguments are administrator configuration, never browser input. No shell.
        child_env={k:v for k,v in os.environ.items() if k not in {'TACTIX_CONTROL_TOKEN','TACTIX_PROVIDER_COMMANDS'}}
        proc=await asyncio.create_subprocess_exec(*command,str(path.resolve()),env=child_env,start_new_session=(os.name!='nt'),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,limit=8*1024*1024)
        final=None
        async with asyncio.timeout(7200):
            async for line in proc.stdout:
                event=json.loads(line)
                if event.get('type')=='checkpoint':
                    checkpoint=event['checkpoint']
                    if not isinstance(checkpoint,dict): raise ValueError('잘못된 체크포인트')
                    store.update_run(id,revision,checkpoint=checkpoint)
                elif event.get('type')=='complete':
                    from app.report.validate import validate_report
                    result=event['report']
                    errors, _ = validate_report(result)
                    if errors: raise ValueError('AI 리포트가 스키마 검증을 통과하지 못했습니다.')
                    maximum=sum(s['end_sec']-s['start_sec'] for s in j['config']['sources'])/60
                    if result['meta']['analyzed_minutes']>maximum+0.01:
                        raise ValueError('결과의 분석 시간이 선택한 구간을 초과합니다.')
                    final=result
                else: raise ValueError('알 수 없는 AI 실행 응답입니다.')
            code=await proc.wait()
        if code or final is None: raise ValueError('AI가 정상적인 완료 결과를 반환하지 않았습니다.')
        store.update_run(id,revision,status='completed',result=final)
    except asyncio.CancelledError:
        store.update_run(id,revision,status='awaiting_approval',reason='실행이 중단되었습니다. 재개 승인이 필요합니다.')
        raise
    except Exception as e:
        # Do not expose provider stderr, credentials, or auto retry on any error.
        from app.orchestration.vision import AnalysisError
        message=str(e) if isinstance(e,(ValueError,AnalysisError)) else 'AI 실행 오류 또는 시간 초과. 재개 승인이 필요합니다.'
        store.update_run(id,revision,status='awaiting_approval',reason=message)
    finally:
        if proc and proc.returncode is None:
            if os.name!='nt': os.killpg(proc.pid,signal.SIGKILL)
            else: proc.kill()
            await proc.wait()
