import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from pydantic import ValidationError
from app.orchestration.service import Store, NewJob, Decision, Conflict, execute

def request(**kwargs):
    values=dict(match='A-B',team='A',half='first',added_seconds=120,boundaries_confirmed=True,camera='broadcast',provider='gemini',sources=[dict(kind='youtube',reference='https://youtu.be/example',start_sec=100,end_sec=2920)])
    return NewJob(**(values|kwargs))

def test_half_and_sources_validation():
    for kw in [dict(half='both'),dict(boundaries_confirmed=False),dict(added_seconds=0),dict(source_mode='clips'),dict(sources=[dict(kind='youtube',reference='https://evil.test/',start_sec=0,end_sec=1)])]:
        with pytest.raises(ValidationError):request(**kw)
    assert request(half='second').half=='second'

def test_single_active_concurrent(tmp_path):
    s=Store(tmp_path)
    def create(_):
        try: return s.create(request())['id']
        except Conflict:return None
    with ThreadPoolExecutor(max_workers=4) as pool: ids=list(pool.map(create,range(4)))
    assert sum(bool(i) for i in ids)==1

def test_manual_decision_preserves_checkpoint_and_rules(tmp_path,monkeypatch):
    monkeypatch.delenv('TACTIX_PROVIDER_COMMANDS',raising=False)
    s=Store(tmp_path);j=s.create(request());s.update_run(j['id'],1,checkpoint={'until':42})
    asyncio.run(execute(s,j['id']))
    paused=s.get(j['id']);assert paused['status']=='awaiting_approval'
    with pytest.raises(ValidationError):Decision(revision=1,action='keep',approved=False)
    next=s.decide(j['id'],Decision(revision=1,action='switch',provider='claude',approved=True))
    assert next['provider']=='claude' and next['checkpoint']=={'until':42} and next['rules']==j['rules']
    with pytest.raises(Conflict):s.decide(j['id'],Decision(revision=1,action='keep',approved=True))
    asyncio.run(execute(s,j['id']))
    assert s.get(j['id'])['status']=='awaiting_approval'

def test_restart_requires_approval(tmp_path):
    s=Store(tmp_path);j=s.create(request());s.update_run(j['id'],1,checkpoint={'until':70})
    s=Store(tmp_path);s.recover();assert s.get(j['id'])['status']=='awaiting_approval'
    assert s.get(j['id'])['checkpoint']=={'until':70}
    s.decide(j['id'],Decision(revision=1,action='cancel',approved=True))
    assert s.create(request())['status']=='running'

def test_command_receives_envelope_and_preserves_checkpoint_on_failure(tmp_path,monkeypatch):
    adapter=tmp_path/'adapter.py'
    adapter.write_text("import json,sys\ne=json.load(open(sys.argv[1]))\nassert e['config']['half']=='first'\nprint(json.dumps({'type':'checkpoint','checkpoint':{'source':0,'until':99}}),flush=True)\nsys.exit(1)\n")
    monkeypatch.setenv('TACTIX_PROVIDER_COMMANDS',json.dumps({'gemini':[sys.executable,str(adapter)]}))
    s=Store(tmp_path/'data');j=s.create(request());asyncio.run(execute(s,j['id']))
    assert s.get(j['id'])['status']=='awaiting_approval'
    assert s.get(j['id'])['checkpoint']['until']==99
    assert (s.root/j['id']/'handoff-1.json').exists()

def test_api_auth_and_approval(tmp_path,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.analysis import router,store
    monkeypatch.setenv('TACTIX_CONTROL_TOKEN','test-secret')
    monkeypatch.setenv('TACTIX_ANALYSIS_DIR',str(tmp_path));store.cache_clear()
    app=FastAPI();app.include_router(router)
    with TestClient(app) as c:
        assert c.get('/api/analysis/jobs').status_code==401
        headers={'Authorization':'Bearer test-secret'}
        assert c.post('/api/analysis/jobs',headers=headers,json=request().model_dump()|{'half':'both'}).status_code==422
        response=c.post('/api/analysis/jobs',headers=headers,json=request().model_dump());assert response.status_code==200
        assert c.post('/api/analysis/jobs',headers=headers,json=request().model_dump()).status_code==409
    store.cache_clear()

@pytest.mark.parametrize('minutes,expected',[(20,'completed'),(92.5,'awaiting_approval')])
def test_completion_validates_report_and_half_scope(tmp_path,monkeypatch,minutes,expected):
    fixture=Path(__file__).resolve().parents[3]/'frontend/public/samples/sample_report.json'
    report=json.loads(fixture.read_text());report['meta']['analyzed_minutes']=minutes
    path=tmp_path/'report.json';path.write_text(json.dumps(report))
    adapter=tmp_path/'complete.py'
    adapter.write_text('import json\nprint(json.dumps({"type":"complete","report":json.load(open('+repr(str(path))+'))}))\n')
    monkeypatch.setenv('TACTIX_PROVIDER_COMMANDS',json.dumps({'gemini':[sys.executable,str(adapter)]}))
    s=Store(tmp_path/'data');j=s.create(request());asyncio.run(execute(s,j['id']))
    result=s.get(j['id']);assert result['status']==expected
    if expected=='completed':assert result['result']['meta']['analyzed_minutes']==minutes
