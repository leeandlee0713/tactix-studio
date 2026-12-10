"""FastAPI entrypoint (SPEC 3.7: bind 127.0.0.1 by default)."""
from __future__ import annotations

import inspect

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.analysis import router as analysis_router
from app.api.broadcast import router as broadcast_router
from app.api.jobs import router as jobs_router
from app.api.projects import router as projects_router
from app.api.ws import router as ws_router

app = FastAPI(title="TactiX Studio API", version="2.0.0")

_cors_kwargs: dict = {
    "allow_origins": [
        "https://leeandlee0713.github.io",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "tauri://localhost",
    ],
    "allow_credentials": True,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
}
if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
    _cors_kwargs["allow_private_network"] = True

app.add_middleware(CORSMiddleware, **_cors_kwargs)


@app.middleware("http")
async def private_network_access_header(request: Request, call_next) -> Response:
    """Fallback header for older Starlette versions when PNA preflight arrives."""
    response = await call_next(request)
    if request.headers.get("access-control-request-private-network") == "true":
        response.headers.setdefault("Access-Control-Allow-Private-Network", "true")
    return response


app.include_router(analysis_router)
app.include_router(broadcast_router)
app.include_router(jobs_router)
app.include_router(projects_router)
app.include_router(ws_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
