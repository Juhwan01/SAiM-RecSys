"""Admin 엔드포인트 — 모델 버전 관리, 롤백, 수동 재학습 트리거."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from api.dependencies import get_settings, require_admin_key
from api.config import Settings
from api.notifications import send_slack
from api.rate_limit import limiter
from worker.model_registry import (
    get_version_model_path,
    load_versions,
    rollback,
)

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_key)],
)

logger = logging.getLogger(__name__)


class RollbackRequest(BaseModel):
    version: str


class RetrainResponse(BaseModel):
    status: str
    message: str


@router.get("/versions")
@limiter.limit("10/minute")
async def list_versions(request: Request, settings: Settings = Depends(get_settings)):
    """등록된 모델 버전 목록."""
    versions = load_versions("model/artifacts")
    return {
        "current": versions.get("current"),
        "active_model_version": settings.model_version,
        "history": versions.get("history", []),
    }


@router.post("/rollback")
@limiter.limit("10/minute")
async def rollback_version(
    body: RollbackRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
):
    """특정 버전으로 모델 롤백."""
    try:
        versions = rollback("model/artifacts", body.version)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(400, str(e))

    from api.model_loader import hot_reload

    model_path = get_version_model_path("model/artifacts", body.version)
    try:
        await hot_reload(request.app.state, settings.engine_type, model_path, settings.catalog_dir)
    except Exception:
        logger.exception("Hot-reload failed after rollback to %s", body.version)
        raise HTTPException(500, f"Rollback registry updated but engine reload failed for {body.version}")

    await send_slack(
        settings.slack_webhook_url,
        f"수동 롤백: → {body.version}",
        level="info",
    )

    return {
        "status": "rolled_back",
        "current": versions["current"],
    }


@router.post("/retrain-now", response_model=RetrainResponse)
@limiter.limit("10/minute")
async def retrain_now(request: Request):
    """수동 재학습 트리거.

    프로덕션에서는 Celery 태스크로 전송.
    현재는 Redis pub/sub 메시지 발행.
    """
    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is None:
        return RetrainResponse(status="skipped", message="Redis not available, cannot trigger worker")

    try:
        await redis_client.publish("moobean:retrain", "trigger")
    except (ConnectionError, TimeoutError, OSError) as exc:
        logger.warning("Failed to publish retrain message: %s", exc)
        return RetrainResponse(status="skipped", message=f"Redis publish failed: {exc}")

    return RetrainResponse(status="triggered", message="Retrain message published to Redis")
