"""DB CRUD 함수 — 추천 로그 저장, 피드백 저장, 재학습용 조회, 시계열 집계."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Float, case, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from api.db.models import Feedback, Recommendation

_db_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=5),
    retry=retry_if_exception_type(OperationalError),
    reraise=True,
)


@_db_retry
async def save_recommendation(
    session: AsyncSession,
    *,
    request_id: uuid.UUID,
    user_id: int,
    model_version: str,
    user_context: dict[str, Any],
    ucb_scores: dict[str, float],
    recommended_exercises: list[str],
    session_date: str,
) -> Recommendation:
    """추천 결과를 DB에 저장."""
    rec = Recommendation(
        id=request_id,
        user_id=user_id,
        model_version=model_version,
        user_context=user_context,
        ucb_scores=ucb_scores,
        recommended_exercises=recommended_exercises,
        session_date=session_date,
    )
    session.add(rec)
    await session.commit()
    return rec


@_db_retry
async def save_feedback(
    session: AsyncSession,
    *,
    recommendation_id: uuid.UUID,
    user_id: int,
    completed: bool,
    perceived_rpe: float | None,
    exercises_completed: list[str],
    exercises_skipped: list[str],
    rewards: dict[str, float],
) -> Feedback:
    """피드백을 DB에 저장."""
    fb = Feedback(
        recommendation_id=recommendation_id,
        user_id=user_id,
        completed=completed,
        perceived_rpe=perceived_rpe,
        exercises_completed=exercises_completed,
        exercises_skipped=exercises_skipped,
        rewards=rewards,
    )
    session.add(fb)
    await session.commit()
    return fb


async def get_unused_feedback(
    session: AsyncSession,
    limit: int = 10000,
) -> list[Feedback]:
    """재학습에 사용되지 않은 피드백 조회."""
    stmt = (
        select(Feedback)
        .where(Feedback.used_in_retrain.is_(False))
        .order_by(Feedback.created_at)
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def mark_feedback_used(
    session: AsyncSession,
    feedback_ids: list[uuid.UUID],
) -> None:
    """피드백을 재학습 사용 완료로 마킹."""
    if not feedback_ids:
        return
    stmt = (
        update(Feedback)
        .where(Feedback.id.in_(feedback_ids))
        .values(used_in_retrain=True)
    )
    await session.execute(stmt)
    await session.commit()


async def get_feedback_trend(
    session: AsyncSession,
    days: int = 30,
    bucket: str = "day",
) -> list[dict[str, Any]]:
    """일별/주별 피드백 메트릭 시계열 집계.

    Returns:
        [{date, feedback_count, session_completion_rate,
          exercise_acceptance_rate, avg_rpe_deviation, avg_reward}, ...]
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)
    trunc_fn = func.date_trunc(bucket, Feedback.created_at)

    stmt = (
        select(
            trunc_fn.label("bucket_date"),
            func.count().label("feedback_count"),
            (
                func.sum(case((Feedback.completed.is_(True), 1), else_=0))
                / func.cast(func.count(), Float)
            ).label("session_completion_rate"),
            (
                func.sum(func.array_length(Feedback.exercises_completed, 1))
                / func.cast(
                    func.sum(func.array_length(Feedback.exercises_completed, 1))
                    + func.sum(func.coalesce(func.array_length(Feedback.exercises_skipped, 1), 0)),
                    Float,
                )
            ).label("exercise_acceptance_rate"),
            func.avg(
                func.abs(Feedback.perceived_rpe - 6.5)
            ).label("avg_rpe_deviation"),
        )
        .where(Feedback.created_at >= since)
        .group_by(trunc_fn)
        .order_by(trunc_fn.desc())
    )
    result = await session.execute(stmt)
    rows = result.all()

    return [
        {
            "date": row.bucket_date.strftime("%Y-%m-%d") if row.bucket_date else None,
            "feedback_count": row.feedback_count,
            "session_completion_rate": (
                round(float(row.session_completion_rate), 4)
                if row.session_completion_rate is not None else None
            ),
            "exercise_acceptance_rate": (
                round(float(row.exercise_acceptance_rate), 4)
                if row.exercise_acceptance_rate is not None else None
            ),
            "avg_rpe_deviation": (
                round(float(row.avg_rpe_deviation), 4)
                if row.avg_rpe_deviation is not None else None
            ),
        }
        for row in rows
    ]


async def get_feedback_by_model_version(
    session: AsyncSession,
    days: int = 30,
) -> dict[str, dict[str, Any]]:
    """모델 버전별 피드백 성능 비교.

    Returns:
        {model_version: {feedback_count, avg_reward, session_completion_rate}}
    """
    since = datetime.now(timezone.utc) - timedelta(days=days)

    stmt = (
        select(
            Recommendation.model_version,
            func.count().label("feedback_count"),
            (
                func.sum(case((Feedback.completed.is_(True), 1), else_=0))
                / func.cast(func.count(), Float)
            ).label("session_completion_rate"),
        )
        .join(Recommendation, Recommendation.id == Feedback.recommendation_id)
        .where(Feedback.created_at >= since)
        .group_by(Recommendation.model_version)
    )
    result = await session.execute(stmt)
    rows = result.all()

    return {
        row.model_version: {
            "feedback_count": row.feedback_count,
            "session_completion_rate": (
                round(float(row.session_completion_rate), 4)
                if row.session_completion_rate is not None else None
            ),
        }
        for row in rows
    }
