"""Authenticated orchestration API, distinct from legacy CV/demo endpoints."""
import asyncio
import hmac
import os
import uuid
from functools import lru_cache
from pathlib import Path
from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from app.orchestration.service import Conflict, Decision, NewJob, Store, DEFAULTS, execute


def authorize(authorization: str = Header(default='')):
    token=os.getenv('TACTIX_CONTROL_TOKEN','')
    if not token: raise HTTPException(503,'분석 서버의 제어 토큰이 설정되지 않았습니다.')
    if not hmac.compare_digest(authorization, 'Bearer '+token): raise HTTPException(401,'분석 서버 인증이 필요합니다.')

router=APIRouter(prefix='/api/analysis',tags=['analysis'],dependencies=[Depends(authorize)])
tasks=set()
@lru_cache
def store():
    s=Store(Path(os.getenv('TACTIX_ANALYSIS_DIR','data/analysis')).resolve()); s.recover(); return s

def launch(id):
    task=asyncio.create_task(execute(store(),id)); tasks.add(task); task.add_done_callback(tasks.discard)

def handle(fn):
    try: return fn()
    except KeyError: raise HTTPException(404,'작업이 없습니다.')
    except Conflict as e: raise HTTPException(409,str(e))
    except ValueError as e: raise HTTPException(422,str(e))

@router.get('/config')
def config():
    import json
    configured=json.loads(os.getenv('TACTIX_PROVIDER_COMMANDS','{}'))
    from app.orchestration.vision import readiness, model_for
    ready=readiness()
    return {'rules':DEFAULTS,'providers':{p:bool(configured.get(p)) or ready.get(p,False) for p in ['gpt','gemini','claude','codex','antigravity']}, 'models':{p:model_for(p) for p in ready}, 'analysis_mode':'sampled_vision', 'sampling_fps':1}

@router.get('/jobs')
def list_jobs(): return store().list()

@router.post('/jobs')
async def create(req:NewJob):
    j=handle(lambda:store().create(req)); launch(j['id']); return j

@router.get('/jobs/{id}')
def get(id:str): return handle(lambda:store().get(id))

@router.post('/jobs/{id}/decision')
async def decision(id:str,req:Decision):
    j=handle(lambda:store().decide(id,req))
    if j['status']=='running': launch(id)
    return j

@router.post('/uploads')
async def upload(file:UploadFile=File(...)):
    if Path(file.filename or '').suffix.lower() not in {'.mp4','.webm','.mov','.mkv','.avi'}:
        raise HTTPException(422,'지원 영상 형식: MP4, WebM, MOV, MKV, AVI')
    directory=store().root/'uploads'; directory.mkdir(exist_ok=True)
    id=str(uuid.uuid4()); path=directory/id; size=0
    try:
        with path.open('wb') as out:
            while chunk:=await file.read(1024*1024):
                size+=len(chunk)
                if size>4*1024**3: raise HTTPException(413,'영상은 4GB 이하로 업로드하세요.')
                out.write(chunk)
        if not size: raise HTTPException(422,'빈 파일입니다.')
    except BaseException:
        path.unlink(missing_ok=True); raise
    finally: await file.close()
    from app.orchestration.vision import duration, AnalysisError
    try: seconds=await duration(path)
    except AnalysisError:
        path.unlink(missing_ok=True)
        raise HTTPException(422,'유효한 영상 파일이 아니거나 길이를 확인할 수 없습니다.')
    return {'id':id,'name':file.filename,'bytes':size,'duration_sec':seconds}
