import asyncio
import json
import subprocess
import uuid
from pathlib import Path
import httpx
import pytest
from app.orchestration import vision as v
from app.orchestration.service import Store, NewJob, Decision


def scene(start=0,end=2):
    return {'scenes':[{'start_sec':start,'end_sec':end,'state':'unknown','phase':None,'third':None,'structure':'','height':'','observation':'영상 표본 확인','uncertainty':'테스트 영상은 축구 장면이 아닙니다.','evidence_seconds':[start]}]}

@pytest.mark.parametrize('provider',['gpt','gemini','claude'])
def test_real_image_payloads_and_parsing(provider,tmp_path,monkeypatch):
    monkeypatch.setenv(v.PROVIDERS[provider][0],'test-only-credential')
    jpeg=tmp_path/'frame.jpg';jpeg.write_bytes(b'\xff\xd8\xff\xd9')
    captured=[]; raw=json.dumps(scene())
    def handler(request):
        data=json.loads(request.content);captured.append(data)
        assert 'test-only-credential' not in request.content.decode()
        if provider=='gpt': return httpx.Response(200,json={'status':'completed','output':[{'content':[{'type':'output_text','text':raw}]}]})
        if provider=='claude': return httpx.Response(200,json={'stop_reason':'end_turn','content':[{'type':'text','text':raw}]})
        return httpx.Response(200,json={'status':'completed','steps':[{'content':[{'type':'text','text':raw}]}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await v.ask(provider,'analyze',[(0,jpeg)],client=c)
    assert asyncio.run(run()).scenes[0].state=='unknown'
    assert '/9j/2Q==' in json.dumps(captured[0])

@pytest.mark.parametrize('status',[401,403,429,500])
def test_error_never_retries_or_leaks_secrets(status,monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','super-secret');calls=[]
    def handler(req):calls.append(req);return httpx.Response(status,json={'error':'super-secret'})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await v.ask('gpt','analyze',[],client=c)
    with pytest.raises(v.AnalysisError) as e:asyncio.run(run())
    assert 'super-secret' not in str(e.value);assert len(calls)==1


def test_youtube_is_clipped_by_official_api(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY','test-only');captured=[]
    def handler(req):
        captured.append(json.loads(req.content));return httpx.Response(200,json={'status':'completed','steps':[{'content':[{'type':'text','text':json.dumps(scene(50,52))}]}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await v.ask('gemini','analyze',[],client=c,video={'url':'https://youtu.be/example','start':50,'end':52})
    asyncio.run(run());video=captured[0]['input'][-1]
    assert video['processing']=={'type':'static','start_offset':'50s','end_offset':'52s','fps':1,'content_layers':['frames']}


def test_bounds_and_exclusions():
    v.validate_chunk(v.ChunkAnalysis.model_validate(scene()),0,2,[0,1])
    with pytest.raises(v.AnalysisError):v.validate_chunk(v.ChunkAnalysis.model_validate(scene(0,4)),0,2,[0,1])
    bad=scene();bad['scenes'][0]['phase']='attack'
    with pytest.raises(v.AnalysisError):v.validate_chunk(v.ChunkAnalysis.model_validate(bad),0,2,[0,1])


def test_ffmpeg_video_pipeline_and_cross_provider_resume(tmp_path,monkeypatch):
    s=Store(tmp_path/'store');upload=s.root/'uploads';upload.mkdir();id=str(uuid.uuid4())
    subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=5','-t','4','-c:v','libx264','-f','mp4',str(upload/id)],check=True)
    req=NewJob(match='Fixture',team='A',half='second',added_seconds=0,boundaries_confirmed=True,camera='broadcast',provider='gpt',sources=[{'kind':'upload','reference':id,'start_sec':0,'end_sec':4}])
    job=s.create(req);monkeypatch.setattr(v,'CHUNK_SECONDS',2)
    calls=[]
    async def first(provider,prompt,frames):
        calls.append((provider,[t for t,_ in frames]));assert all(p.read_bytes().startswith(b'\xff\xd8') for _,p in frames)
        if frames[0][0]>=2: raise v.AnalysisError('quota')
        return v.ChunkAnalysis.model_validate(scene(0,2))
    with pytest.raises(v.AnalysisError):asyncio.run(v.analyze(s,job,first))
    assert len(s.get(job['id'])['checkpoint']['vision_v1']['chunks'])==1
    s.update_run(job['id'],1,status='awaiting_approval')
    job=s.decide(job['id'],Decision(revision=1,approved=True,action='switch',provider='claude'))
    async def second(provider,prompt,frames):
        assert provider=='claude' and frames[0][0]==2
        return v.ChunkAnalysis.model_validate(scene(2,4))
    asyncio.run(v.analyze(s,job,second));result=s.get(job['id'])
    assert result['status']=='completed'
    assert [c['provider'] for c in result['result']['chunks']]==['gpt','claude']
    assert result['result']['measured_metrics'] is None


def test_missing_api_key_stops_before_decode(tmp_path,monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY',raising=False)
    s=Store(tmp_path);j=s.create(NewJob(match='M',team='A',half='first',added_seconds=0,boundaries_confirmed=True,camera='broadcast',provider='gemini',sources=[{'kind':'youtube','reference':'https://youtu.be/example','start_sec':0,'end_sec':30}]))
    with pytest.raises(v.AnalysisError,match='GEMINI_API_KEY'):asyncio.run(v.analyze(s,j))

def test_native_missing_key_is_saved_as_manual_pause(tmp_path,monkeypatch):
    from app.orchestration.service import execute
    monkeypatch.delenv('GEMINI_API_KEY',raising=False);monkeypatch.delenv('TACTIX_PROVIDER_COMMANDS',raising=False)
    s=Store(tmp_path);j=s.create(NewJob(match='M',team='A',half='first',added_seconds=0,boundaries_confirmed=True,camera='broadcast',provider='gemini',sources=[{'kind':'youtube','reference':'https://youtu.be/example','start_sec':0,'end_sec':30}]))
    asyncio.run(execute(s,j['id']))
    saved=s.get(j['id']);assert saved['status']=='awaiting_approval' and 'GEMINI_API_KEY' in saved['reason']


def test_invalid_uploaded_video_is_removed(tmp_path,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.analysis import router,store
    monkeypatch.setenv('TACTIX_ANALYSIS_DIR',str(tmp_path));monkeypatch.setenv('TACTIX_CONTROL_TOKEN','fixture-token');store.cache_clear()
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:
        response=client.post('/api/analysis/uploads',headers={'Authorization':'Bearer fixture-token'},files={'file':('fake.mp4',b'not-a-video','video/mp4')})
        assert response.status_code==422
        assert list((tmp_path/'uploads').iterdir())==[]
    store.cache_clear()
