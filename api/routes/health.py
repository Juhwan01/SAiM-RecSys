"""헬스체크 + 레디니스 프로브."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(request: Request):
    """프로세스 생존 확인 (LB health check)."""
    start_time: float = getattr(request.app.state, "start_time", time.time())
    return {
        "status": "ok",
        "uptime_seconds": round(time.time() - start_time, 1),
    }


@router.get("/ready")
async def ready(request: Request):
    """모델 로드 완료 확인 (k8s readiness probe)."""
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        return {"status": "not_ready"}
    return {
        "status": "ready",
        "model_version": request.app.state.settings.model_version,
        "n_exercises": len(engine.exercise_ids),
    }
