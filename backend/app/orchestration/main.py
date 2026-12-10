"""Strict single-half control server, no legacy unbounded CV endpoints.
Run with ONE worker: uvicorn app.orchestration.main:app --host 127.0.0.1 --port 8100
"""
from contextlib import asynccontextmanager
import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.analysis import router, store, tasks

@asynccontextmanager
async def lifespan(app):
    store()
    yield
    pending=list(tasks)
    for task in pending:task.cancel()
    await asyncio.gather(*pending,return_exceptions=True)

app=FastAPI(title='TactiX half analysis control',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['https://leeandlee0713.github.io','http://localhost:5173','http://127.0.0.1:5173','http://localhost:3000','http://127.0.0.1:3000'],allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type'])
app.include_router(router)
@app.get('/health')
def health():return {'status':'ok','scope':'single-half'}
