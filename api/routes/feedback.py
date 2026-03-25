"""POST /api/v1/feedback — 운동 세션 피드백 수집."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_db_session
from api.db import repository as repo
from api.rate_limit import limiter
from api.monitoring import (
    FEEDBACK_TOTAL,
    REWARD_VALUE,
    SESSION_COMPLETED_TOTAL,
    SESSION_FEEDBACK_TOTAL,
    EXERCISES_ACCEPTED_TOTAL,
    EXERCISES_OFFERED_TOTAL,
    RPE_DEVIATION,
)
from api.reward_calculator import compute_rewards, compute_reward_signals

router = APIRouter(prefix="/api/v1", tags=["feedback"])

logger = logging.getLogger(__name__)


class FeedbackRequest(BaseModel):
    """피드백 요청."""

    recommendation_id: UUID
    user_id: int
    completed: bool
    perceived_rpe: float | None = Field(ge=1, le=10, default=None)
    exercises_completed: list[str]
    exercises_skipped: list[str] = []


class FeedbackResponse(BaseModel):
    """피드백 응답."""

    status: str
    rewards_computed: dict[str, float]


@router.post("/feedback", response_model=FeedbackResponse)
@limiter.limit("30/minute")
async def feedback(
    body: FeedbackRequest,
    request: Request,
    db: AsyncSession | None = Depends(get_db_session),
):
    """유저 피드백 → reward 계산 → DB 저장."""
    if db is None:
        raise HTTPException(503, "Database not configured")

    if not body.exercises_completed and not body.exercises_skipped:
        raise HTTPException(400, "exercises_completed 또는 exercises_skipped 중 하나는 있어야 합니다.")

    rewards = compute_rewards(
        exercises_completed=body.exercises_completed,
        exercises_skipped=body.exercises_skipped,
        completed=body.completed,
        perceived_rpe=body.perceived_rpe,
    )

    reward_signals = compute_reward_signals(
        exercises_completed=body.exercises_completed,
        exercises_skipped=body.exercises_skipped,
        completed=body.completed,
        perceived_rpe=body.perceived_rpe,
    )

    try:
        await repo.save_feedback(
            db,
            recommendation_id=body.recommendation_id,
            user_id=body.user_id,
            completed=body.completed,
            perceived_rpe=body.perceived_rpe,
            exercises_completed=body.exercises_completed,
            exercises_skipped=body.exercises_skipped,
            rewards=reward_signals,
        )
    except Exception:
        logger.exception(
            "Failed to save feedback to DB (recommendation_id=%s, user_id=%d)",
            body.recommendation_id, body.user_id,
        )
        raise HTTPException(500, "피드백 저장에 실패했습니다.")

    FEEDBACK_TOTAL.inc()
    for reward_val in rewards.values():
        REWARD_VALUE.observe(reward_val)

    # ── 온라인 메트릭 계측 ──
    SESSION_FEEDBACK_TOTAL.inc()
    if body.completed:
        SESSION_COMPLETED_TOTAL.inc()

    n_completed = len(body.exercises_completed)
    n_skipped = len(body.exercises_skipped)
    EXERCISES_ACCEPTED_TOTAL.inc(n_completed)
    EXERCISES_OFFERED_TOTAL.inc(n_completed + n_skipped)

    if body.perceived_rpe is not None:
        RPE_DEVIATION.observe(abs(body.perceived_rpe - 6.5))

    return FeedbackResponse(status="accepted", rewards_computed=rewards)
