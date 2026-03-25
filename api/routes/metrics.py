"""모델 헬스 메트릭 엔드포인트."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_db_session, get_settings, require_admin_key
from api.db import repository as repo
from api.notifications import send_slack
from api.config import Settings
from api.rate_limit import limiter
from api.monitoring import (
    RECOMMEND_TOTAL,
    FEEDBACK_TOTAL,
    REWARD_VALUE,
    SESSION_COMPLETED_TOTAL,
    SESSION_FEEDBACK_TOTAL,
    EXERCISES_ACCEPTED_TOTAL,
    EXERCISES_OFFERED_TOTAL,
    RPE_DEVIATION,
    SUBSTITUTE_APPLY_TOTAL,
)
from worker.model_registry import load_versions

router = APIRouter(
    prefix="/admin",
    tags=["metrics"],
    dependencies=[Depends(require_admin_key)],
)


@router.get("/model-health")
@limiter.limit("10/minute")
async def model_health(
    request: Request,
    settings: Settings = Depends(get_settings),
):
    """모델 운영 상태 요약."""
    versions = load_versions("model/artifacts")
    current = versions.get("current")

    current_metrics = {}
    last_retrain = None
    if current and versions.get("history"):
        entry = next(
            (h for h in versions["history"] if h["version"] == current),
            None,
        )
        if entry:
            current_metrics = entry.get("metrics", {})
            last_retrain = entry.get("created_at")

    return {
        "model_version": current or settings.model_version,
        "last_retrain": last_retrain,
        "metrics": current_metrics,
        "total_versions": len(versions.get("history", [])),
    }


def _safe_ratio(numerator: float, denominator: float) -> float | None:
    """0 나누기 방지. 데이터 없으면 None 반환."""
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _counter_value(counter) -> float:
    """Prometheus Counter의 현재 값을 읽는다 (공식 collect API)."""
    samples = counter.collect()[0].samples
    for s in samples:
        if s.name.endswith("_total") or s.name == counter._name:
            return s.value
    return 0.0


def _histogram_stats(histogram) -> dict:
    """Prometheus Histogram에서 합계/개수/평균을 읽는다 (공식 collect API)."""
    samples = histogram.collect()[0].samples
    total = 0.0
    count = 0
    for s in samples:
        if s.name.endswith("_sum"):
            total = s.value
        elif s.name.endswith("_count"):
            count = int(s.value)
    return {
        "sum": round(total, 4),
        "count": count,
        "mean": round(total / count, 4) if count > 0 else None,
    }


@router.get("/online-metrics")
@limiter.limit("10/minute")
async def online_metrics(request: Request):
    """온라인 메트릭 대시보드 — Prometheus 카운터 기반 비율 계산."""
    total_feedbacks = _counter_value(SESSION_FEEDBACK_TOTAL)
    total_completed = _counter_value(SESSION_COMPLETED_TOTAL)
    total_exercises_accepted = _counter_value(EXERCISES_ACCEPTED_TOTAL)
    total_exercises_offered = _counter_value(EXERCISES_OFFERED_TOTAL)
    total_recommendations = _counter_value(RECOMMEND_TOTAL)
    total_feedback_submissions = _counter_value(FEEDBACK_TOTAL)
    total_substitutions = _counter_value(SUBSTITUTE_APPLY_TOTAL)

    reward_stats = _histogram_stats(REWARD_VALUE)
    rpe_stats = _histogram_stats(RPE_DEVIATION)

    return {
        "session_completion_rate": _safe_ratio(total_completed, total_feedbacks),
        "exercise_acceptance_rate": _safe_ratio(
            total_exercises_accepted, total_exercises_offered
        ),
        "avg_rpe_deviation": rpe_stats["mean"],
        "avg_reward": reward_stats["mean"],
        "substitute_usage_rate": _safe_ratio(
            total_substitutions, total_recommendations
        ),
        "feedback_coverage_rate": _safe_ratio(
            total_feedback_submissions, total_recommendations
        ),
        "sample_counts": {
            "total_feedbacks": int(total_feedbacks),
            "total_recommendations": int(total_recommendations),
            "total_substitutions": int(total_substitutions),
            "rpe_samples": rpe_stats["count"],
        },
    }


logger = logging.getLogger(__name__)


def _compute_alerts(trend: list[dict]) -> list[str]:
    """최근 7일 vs 이전 7일 비교하여 성능 저하 알림 생성."""
    if not trend:
        return ["no_recent_feedback"]

    recent = [r for r in trend if r.get("date") and _within_days(r["date"], 7)]
    previous = [r for r in trend if r.get("date") and _within_days(r["date"], 14) and not _within_days(r["date"], 7)]

    if not recent:
        return ["no_recent_feedback"]

    alerts = []

    recent_cr = _avg_metric(recent, "session_completion_rate")
    prev_cr = _avg_metric(previous, "session_completion_rate")
    if recent_cr is not None and prev_cr is not None and prev_cr > 0:
        if (prev_cr - recent_cr) / prev_cr >= 0.10:
            alerts.append("completion_declining")

    return alerts


def _within_days(date_str: str, days: int) -> bool:
    """날짜 문자열이 최근 N일 이내인지 확인."""
    d = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d >= datetime.now(timezone.utc) - timedelta(days=days)


def _avg_metric(rows: list[dict], key: str) -> float | None:
    """리스트의 특정 메트릭 가중 평균 (feedback_count 가중)."""
    total_count = sum(r.get("feedback_count", 0) for r in rows)
    if total_count == 0:
        return None
    weighted = sum(
        (r.get(key) or 0) * r.get("feedback_count", 0)
        for r in rows
    )
    return weighted / total_count


@router.get("/performance-trend")
@limiter.limit("10/minute")
async def performance_trend(
    request: Request,
    days: int = Query(default=30, ge=1, le=90),
    bucket: Literal["day", "week"] = Query(default="day"),
    db: AsyncSession | None = Depends(get_db_session),
):
    """피드백 기반 성능 시계열 트렌드 + 모델 버전별 비교 + 알림."""
    if db is None:
        raise HTTPException(503, "Database not configured")

    trend = await repo.get_feedback_trend(db, days=days, bucket=bucket)
    by_version = await repo.get_feedback_by_model_version(db, days=days)
    alerts = _compute_alerts(trend)

    if alerts:
        settings = Settings()
        for alert in alerts:
            await send_slack(
                settings.slack_webhook_url,
                f"성능 알림: {alert}",
                level="warning",
                dedup_key=f"perf_alert_{alert}",
            )

    start_date = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    return {
        "period": {"start": start_date, "end": end_date, "bucket": bucket},
        "trend": trend,
        "by_model_version": by_version,
        "alerts": alerts,
    }
