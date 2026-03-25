"""Prometheus 커스텀 메트릭."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram


# ── 추천 ──
RECOMMEND_LATENCY = Histogram(
    "moobean_recommend_latency_seconds",
    "Recommendation endpoint latency",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0),
)

RECOMMEND_TOTAL = Counter(
    "moobean_recommend_total",
    "Total recommendation requests",
)

CACHE_HIT_TOTAL = Counter(
    "moobean_cache_hit_total",
    "Redis cache hits for recommendations",
)

# ── 피드백 ──
FEEDBACK_TOTAL = Counter(
    "moobean_feedback_total",
    "Total feedback submissions",
)

REWARD_VALUE = Histogram(
    "moobean_reward_value",
    "Distribution of computed reward values",
    buckets=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)

# ── 모델 ──
MODEL_VERSION_INFO = Gauge(
    "moobean_model_version_info",
    "Current model version (label)",
    ["version"],
)

INJURY_VIOLATIONS = Counter(
    "moobean_injury_violations_total",
    "Injury safety violations (should always be 0)",
)

# ── 다양성 ──
UNIQUE_EXERCISES_RECOMMENDED = Gauge(
    "moobean_unique_exercises_recommended",
    "Number of unique exercises recommended in recent window",
)

# ── 온라인 메트릭 (Tier 1: 비즈니스 KPI) ──
SESSION_COMPLETED_TOTAL = Counter(
    "moobean_session_completed_total",
    "Feedback sessions marked as completed",
)

SESSION_FEEDBACK_TOTAL = Counter(
    "moobean_session_feedback_total",
    "Total feedback sessions received",
)

EXERCISES_ACCEPTED_TOTAL = Counter(
    "moobean_exercises_accepted_total",
    "Exercises completed by users",
)

EXERCISES_OFFERED_TOTAL = Counter(
    "moobean_exercises_offered_total",
    "Total exercises offered (completed + skipped)",
)

RPE_DEVIATION = Histogram(
    "moobean_rpe_deviation",
    "Absolute RPE deviation from target",
    buckets=(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0),
)

# ── 온라인 메트릭 (Tier 2: 운영 건강) ──
SUBSTITUTE_APPLY_TOTAL = Counter(
    "moobean_substitute_apply_total",
    "Substitute apply requests",
)
