"""Moobean API 부하 테스트.

사용법:
  # 로컬 (Docker Compose)
  uv run locust -f loadtest/locustfile.py --host http://localhost:8000

  # 프로덕션
  uv run locust -f loadtest/locustfile.py --host https://api.moobean.example.com

  # Headless (CI용)
  uv run locust -f loadtest/locustfile.py --host http://localhost:8000 \
    --headless -u 50 -r 5 -t 60s --csv loadtest/results
"""

from __future__ import annotations

import random
import uuid

from locust import HttpUser, between, tag, task

# ── 튜닝 파라미터 (부하 수준에 맞게 조정) ──────────────────────────
# wait_time: 각 유저가 task 사이에 대기하는 시간 (초)
#   - 짧을수록 RPS 증가 (0.5~1: 공격적, 1~3: 일반, 3~5: 보수적)
WAIT_MIN = 1
WAIT_MAX = 3

# task weight: 엔드포인트별 호출 비중 (실제 사용 패턴에 맞게 조정)
#   - 세션당: 추천 1회 → 대체 0~2회 → 피드백 1회
WEIGHT_HEALTH = 1       # /health, /ready
WEIGHT_RECOMMEND = 10   # /api/v1/recommend (핵심 경로)
WEIGHT_FEEDBACK = 5     # /api/v1/feedback
WEIGHT_SUBSTITUTE = 2   # /api/v1/substitute/candidates
# ────────────────────────────────────────────────────────────────────

# ── 6개 클러스터 페르소나 ──

PERSONAS = [
    {
        "user_id": 1,
        "gender": "F",
        "age": 38,
        "weight_kg": 81.0,
        "body_fat_pct": 26.9,
        "cluster_id": 0,
        "goal_weight": 1,
        "goal_strength": 0,
        "goal_health": 0,
        "has_injury": 0,
        "pain_back": 0,
        "pain_knee": 0,
        "pain_hip": 0,
        "lifestyle_active": 0,
        "weekly_sessions": 2.0,
        "avg_rpe": 4.5,
        "effective_volume": 25.0,
        "completion_rate": 0.65,
        "split_pattern": "full_body",
    },
    {
        "user_id": 2,
        "gender": "F",
        "age": 26,
        "weight_kg": 67.0,
        "body_fat_pct": 19.5,
        "cluster_id": 1,
        "goal_weight": 0,
        "goal_strength": 1,
        "goal_health": 0,
        "has_injury": 0,
        "pain_back": 0,
        "pain_knee": 0,
        "pain_hip": 0,
        "lifestyle_active": 1,
        "weekly_sessions": 4.0,
        "avg_rpe": 6.5,
        "effective_volume": 60.0,
        "completion_rate": 0.85,
        "split_pattern": "ppl",
    },
    {
        "user_id": 3,
        "gender": "M",
        "age": 30,
        "weight_kg": 62.6,
        "body_fat_pct": 34.1,
        "cluster_id": 2,
        "goal_weight": 0,
        "goal_strength": 1,
        "goal_health": 0,
        "has_injury": 0,
        "pain_back": 0,
        "pain_knee": 0,
        "pain_hip": 0,
        "lifestyle_active": 1,
        "weekly_sessions": 5.0,
        "avg_rpe": 7.0,
        "effective_volume": 80.0,
        "completion_rate": 0.9,
        "split_pattern": "3_split",
    },
    {
        "user_id": 4,
        "gender": "M",
        "age": 31,
        "weight_kg": 53.1,
        "body_fat_pct": 23.6,
        "cluster_id": 3,
        "goal_weight": 0,
        "goal_strength": 1,
        "goal_health": 1,
        "has_injury": 0,
        "pain_back": 0,
        "pain_knee": 0,
        "pain_hip": 0,
        "lifestyle_active": 1,
        "weekly_sessions": 3.0,
        "avg_rpe": 5.5,
        "effective_volume": 45.0,
        "completion_rate": 0.75,
        "split_pattern": "2_split",
    },
    {
        "user_id": 5,
        "gender": "M",
        "age": 58,
        "weight_kg": 62.8,
        "body_fat_pct": 32.1,
        "cluster_id": 4,
        "goal_weight": 1,
        "goal_strength": 0,
        "goal_health": 1,
        "has_injury": 1,
        "pain_back": 1,
        "pain_knee": 1,
        "pain_hip": 0,
        "lifestyle_active": 0,
        "weekly_sessions": 2.0,
        "avg_rpe": 4.0,
        "effective_volume": 20.0,
        "completion_rate": 0.6,
        "split_pattern": "full_body",
    },
    {
        "user_id": 6,
        "gender": "F",
        "age": 61,
        "weight_kg": 63.5,
        "body_fat_pct": 20.2,
        "cluster_id": 5,
        "goal_weight": 1,
        "goal_strength": 0,
        "goal_health": 1,
        "has_injury": 1,
        "pain_back": 0,
        "pain_knee": 1,
        "pain_hip": 1,
        "lifestyle_active": 0,
        "weekly_sessions": 2.0,
        "avg_rpe": 4.0,
        "effective_volume": 15.0,
        "completion_rate": 0.55,
        "split_pattern": "full_body",
    },
]


class MoobeanUser(HttpUser):
    """일반 사용자 시나리오: 추천 → 피드백 흐름."""

    wait_time = between(WAIT_MIN, WAIT_MAX)

    def on_start(self):
        """유저별 랜덤 페르소나 할당."""
        self.persona = random.choice(PERSONAS)
        self.last_recommend_response = None

    @tag("health")
    @task(WEIGHT_HEALTH)
    def health_check(self):
        self.client.get("/health", name="/health")

    @tag("health")
    @task(WEIGHT_HEALTH)
    def ready_check(self):
        self.client.get("/ready", name="/ready")

    @tag("recommend")
    @task(WEIGHT_RECOMMEND)
    def recommend(self):
        """추천 요청 — 가장 빈번한 API 호출."""
        payload = {
            "user": self.persona,
            "session_number": random.randint(1, 50),
            "session_date": "2026-03-23",
        }
        with self.client.post(
            "/api/v1/recommend",
            json=payload,
            name="/api/v1/recommend",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                self.last_recommend_response = resp.json()
                resp.success()
            elif resp.status_code == 429:
                resp.success()  # rate limit은 정상 동작
            else:
                resp.failure(f"Status {resp.status_code}")

    @tag("feedback")
    @task(WEIGHT_FEEDBACK)
    def feedback(self):
        """피드백 제출 — 추천 후 발생."""
        if not self.last_recommend_response:
            return

        session = self.last_recommend_response.get("session", {})
        exercises = session.get("exercises", [])
        exercise_ids = [e["exercise_id"] for e in exercises]

        if not exercise_ids:
            return

        completed = exercise_ids[: random.randint(1, len(exercise_ids))]
        skipped = [eid for eid in exercise_ids if eid not in completed]

        payload = {
            "recommendation_id": self.last_recommend_response.get(
                "request_id", str(uuid.uuid4())
            ),
            "user_id": self.persona["user_id"],
            "completed": len(skipped) == 0,
            "perceived_rpe": round(random.uniform(4.0, 9.0), 1),
            "exercises_completed": completed,
            "exercises_skipped": skipped,
        }
        with self.client.post(
            "/api/v1/feedback",
            json=payload,
            name="/api/v1/feedback",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
            else:
                resp.failure(f"Status {resp.status_code}")

    @tag("substitute")
    @task(WEIGHT_SUBSTITUTE)
    def substitute_candidates(self):
        """대체 운동 후보 조회."""
        if not self.last_recommend_response:
            return

        session = self.last_recommend_response.get("session", {})
        exercises = session.get("exercises", [])
        if not exercises:
            return

        target = random.choice(exercises)
        payload = {
            "user": self.persona,
            "session": session,
            "exercise_id": target["exercise_id"],
        }
        with self.client.post(
            "/api/v1/substitute/candidates",
            json=payload,
            name="/api/v1/substitute/candidates",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
            else:
                resp.failure(f"Status {resp.status_code}")
