"""POST /api/v1/recommend — 운동 세션 추천."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi import APIRouter, Depends, Request

from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_db_session, get_engine, get_redis, get_settings
from api.config import Settings
from api.rate_limit import limiter
from api.monitoring import CACHE_HIT_TOTAL, RECOMMEND_LATENCY, RECOMMEND_TOTAL
from api.schemas import (
    RecommendRequest,
    RecommendResponse,
    Session,
    UCBScoreItem,
)

router = APIRouter(prefix="/api/v1", tags=["recommend"])

logger = logging.getLogger(__name__)


def _cache_key(user_id: int, session_date: str, session_number: int, model_version: str) -> str:
    """동일 유저 + 날짜 + 세션번호 + 모델버전 조합의 캐시 키."""
    raw = f"rec:{model_version}:{user_id}:{session_date}:{session_number}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _run_inference(engine, user_dict: dict, session_number: int, session_date: str, seed: int | None) -> tuple[dict, dict[str, float]]:
    """CPU-bound 추론을 ThreadPoolExecutor에서 실행."""
    scores = engine.predict(user_dict)
    session = engine.recommend_session(
        user=user_dict,
        session_number=session_number,
        session_date=session_date,
        seed=seed,
    )
    return session, scores


def _build_top10(scores: dict[str, float]) -> list[UCBScoreItem]:
    """상위 10개 운동 추출."""
    sorted_items = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:10]
    return [
        UCBScoreItem(exercise_id=eid, score=round(s, 4))
        for eid, s in sorted_items
    ]


@router.post("/recommend", response_model=RecommendResponse)
@limiter.limit("60/minute")
async def recommend(
    body: RecommendRequest,
    request: Request,
    engine=Depends(get_engine),
    redis_client=Depends(get_redis),
    settings: Settings = Depends(get_settings),
    db: AsyncSession | None = Depends(get_db_session),
):
    """유저 컨텍스트 → 완전한 운동 세션 반환."""
    user_dict = body.user.model_dump()
    cache_key = _cache_key(body.user.user_id, body.session_date, body.session_number, settings.model_version)

    # ── 캐시 조회 ──
    if redis_client is not None:
        try:
            cached = await redis_client.get(cache_key)
        except (ConnectionError, TimeoutError, OSError) as exc:
            logger.warning("Redis cache read failed, bypassing: %s", exc)
            cached = None
        if cached is not None:
            CACHE_HIT_TOTAL.inc()
            return RecommendResponse(**json.loads(cached))

    # ── 추론 (ThreadPoolExecutor) ──
    executor: ThreadPoolExecutor = request.app.state.executor
    loop = asyncio.get_running_loop()
    t0 = time.monotonic()
    session_dict, scores = await loop.run_in_executor(
        executor,
        _run_inference,
        engine,
        user_dict,
        body.session_number,
        body.session_date,
        body.seed,
    )
    RECOMMEND_LATENCY.observe(time.monotonic() - t0)
    RECOMMEND_TOTAL.inc()

    # ── 응답 조립 ──
    response = RecommendResponse(
        request_id=uuid4(),
        model_version=settings.model_version,
        session=Session(**session_dict),
        ucb_scores_top10=_build_top10(scores),
    )

    # ── 캐시 저장 ──
    if redis_client is not None:
        try:
            await redis_client.set(
                cache_key,
                response.model_dump_json(),
                ex=settings.cache_ttl_seconds,
            )
        except (ConnectionError, TimeoutError, OSError) as exc:
            logger.warning("Redis cache write failed, skipping: %s", exc)

    # ── DB 저장 (추천 로그 — 재학습 시 컨텍스트 복원용) ──
    if db is not None:
        from api.db import repository as repo

        recommended_ids = [e.exercise_id for e in response.session.exercises]
        scores_dict = {s.exercise_id: s.score for s in response.ucb_scores_top10}
        try:
            await repo.save_recommendation(
                db,
                request_id=response.request_id,
                user_id=body.user.user_id,
                model_version=settings.model_version,
                user_context=user_dict,
                ucb_scores=scores_dict,
                recommended_exercises=recommended_ids,
                session_date=body.session_date,
            )
        except Exception:
            logger.error(
                "Failed to save recommendation to DB (request_id=%s, user_id=%d). "
                "This recommendation will NOT be available for retraining.",
                response.request_id, body.user.user_id,
                exc_info=True,
            )

    return response
