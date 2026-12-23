"""Atoms-Demo FastAPI 入口：先暴露主 Agent（Mike）的规划能力。"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .agents.mike import MikeError, run_mike
from .config import get_settings
from .schemas import MikePlanRequest, MikePlanResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("atoms.api")

settings = get_settings()

app = FastAPI(title="Atoms-Demo API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "agent": "mike",
        "model": settings.mike_model,
        "key_configured": bool(settings.deepseek_api_key),
    }


@app.post("/api/agents/mike/plan", response_model=MikePlanResponse)
async def mike_plan(req: MikePlanRequest) -> MikePlanResponse:
    """主 Agent Mike：输入用户需求（可带当前版本上下文），输出 Plan + Spec。"""
    try:
        return await run_mike(req)
    except MikeError as exc:
        log.warning("mike plan failed: %s", exc)
        msg = str(exc)
        code = 504 if "超时" in msg else 502
        raise HTTPException(status_code=code, detail=msg) from exc
