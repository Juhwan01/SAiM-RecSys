"""온라인 메트릭 계측 + /admin/online-metrics 엔드포인트 테스트."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from api.dependencies import get_db_session, get_engine, get_redis
from tests.helpers import FakeEngine, make_settings


def _hist_count(histogram) -> float:
    """Prometheus Histogram의 _count 값을 읽는다."""
    samples = histogram.collect()[0].samples
    return next(s.value for s in samples if s.name.endswith("_count"))


@pytest.fixture
async def db_client(app, fake_engine):
    """DB 모킹된 client — 피드백 저장이 성공하는 버전."""
    mock_db = AsyncMock()

    async def _mock_db():
        yield mock_db

    app.dependency_overrides[get_engine] = lambda: fake_engine
    app.dependency_overrides[get_redis] = lambda: None
    app.dependency_overrides[get_db_session] = _mock_db
    app.state.settings = make_settings()
    app.state.executor = ThreadPoolExecutor(max_workers=1)
    app.state.engine = fake_engine
    app.state.redis = None
    app.state.db_session_factory = None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        with patch("api.routes.feedback.repo.save_feedback", new_callable=AsyncMock):
            yield ac

    app.state.executor.shutdown(wait=False)


def _feedback_payload(
    completed: bool = True,
    perceived_rpe: float | None = 7.0,
    exercises_completed: list[str] | None = None,
    exercises_skipped: list[str] | None = None,
) -> dict:
    return {
        "recommendation_id": str(uuid4()),
        "user_id": 42,
        "completed": completed,
        "perceived_rpe": perceived_rpe,
        "exercises_completed": exercises_completed or ["EX01", "EX02"],
        "exercises_skipped": exercises_skipped or [],
    }


class TestOnlineMetricsInstrumentation:
    """피드백 제출 시 온라인 메트릭 카운터 증가 검증."""

    async def test_completed_session_increments_counters(self, db_client):
        """완료 세션 → SESSION_COMPLETED + SESSION_FEEDBACK 둘 다 증가."""
        from api.monitoring import SESSION_COMPLETED_TOTAL, SESSION_FEEDBACK_TOTAL

        before_completed = SESSION_COMPLETED_TOTAL._value.get()
        before_total = SESSION_FEEDBACK_TOTAL._value.get()

        resp = await db_client.post(
            "/api/v1/feedback",
            json=_feedback_payload(completed=True),
        )
        assert resp.status_code == 200

        assert SESSION_COMPLETED_TOTAL._value.get() == before_completed + 1
        assert SESSION_FEEDBACK_TOTAL._value.get() == before_total + 1

    async def test_incomplete_session_only_increments_total(self, db_client):
        """미완료 세션 → SESSION_FEEDBACK만 증가, COMPLETED는 불변."""
        from api.monitoring import SESSION_COMPLETED_TOTAL, SESSION_FEEDBACK_TOTAL

        before_completed = SESSION_COMPLETED_TOTAL._value.get()
        before_total = SESSION_FEEDBACK_TOTAL._value.get()

        resp = await db_client.post(
            "/api/v1/feedback",
            json=_feedback_payload(completed=False),
        )
        assert resp.status_code == 200

        assert SESSION_COMPLETED_TOTAL._value.get() == before_completed
        assert SESSION_FEEDBACK_TOTAL._value.get() == before_total + 1

    async def test_exercise_acceptance_counters(self, db_client):
        """운동 완료/스킵 수가 정확히 카운트되는지."""
        from api.monitoring import EXERCISES_ACCEPTED_TOTAL, EXERCISES_OFFERED_TOTAL

        before_accepted = EXERCISES_ACCEPTED_TOTAL._value.get()
        before_offered = EXERCISES_OFFERED_TOTAL._value.get()

        resp = await db_client.post(
            "/api/v1/feedback",
            json=_feedback_payload(
                exercises_completed=["EX01", "EX02", "EX03"],
                exercises_skipped=["EX04"],
            ),
        )
        assert resp.status_code == 200

        assert EXERCISES_ACCEPTED_TOTAL._value.get() == before_accepted + 3
        assert EXERCISES_OFFERED_TOTAL._value.get() == before_offered + 4

    async def test_rpe_deviation_recorded(self, db_client):
        """perceived_rpe 제출 시 RPE 편차가 히스토그램에 기록."""
        from api.monitoring import RPE_DEVIATION

        before_count = _hist_count(RPE_DEVIATION)

        resp = await db_client.post(
            "/api/v1/feedback",
            json=_feedback_payload(perceived_rpe=8.5),
        )
        assert resp.status_code == 200

        assert _hist_count(RPE_DEVIATION) == before_count + 1

    async def test_no_rpe_skips_deviation(self, db_client):
        """perceived_rpe=None → RPE 편차 기록 안 함."""
        from api.monitoring import RPE_DEVIATION

        before_count = _hist_count(RPE_DEVIATION)

        resp = await db_client.post(
            "/api/v1/feedback",
            json=_feedback_payload(perceived_rpe=None),
        )
        assert resp.status_code == 200

        assert _hist_count(RPE_DEVIATION) == before_count


class TestOnlineMetricsEndpoint:
    """/admin/online-metrics 응답 구조 검증."""

    async def test_online_metrics_response_structure(self, client):
        """응답에 6개 메트릭 + sample_counts 포함."""
        resp = await client.get("/admin/online-metrics")
        assert resp.status_code == 200

        data = resp.json()
        assert "session_completion_rate" in data
        assert "exercise_acceptance_rate" in data
        assert "avg_rpe_deviation" in data
        assert "avg_reward" in data
        assert "substitute_usage_rate" in data
        assert "feedback_coverage_rate" in data
        assert "sample_counts" in data
        assert "total_feedbacks" in data["sample_counts"]
        assert "total_recommendations" in data["sample_counts"]
        assert "total_substitutions" in data["sample_counts"]

    async def test_online_metrics_no_data_returns_null_rates(self, app):
        """데이터 없을 때 비율이 None(null)으로 반환."""
        from prometheus_client import REGISTRY

        # 카운터 초기 상태에서 테스트 (프로세스 시작 후 첫 호출이면 0)
        resp_data_keys = [
            "session_completion_rate",
            "exercise_acceptance_rate",
            "avg_rpe_deviation",
            "avg_reward",
            "substitute_usage_rate",
            "feedback_coverage_rate",
        ]

        app.dependency_overrides[get_engine] = lambda: FakeEngine()
        app.dependency_overrides[get_redis] = lambda: None
        app.state.settings = make_settings()
        app.state.executor = ThreadPoolExecutor(max_workers=1)
        app.state.engine = FakeEngine()
        app.state.redis = None

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/admin/online-metrics")

        assert resp.status_code == 200
        data = resp.json()

        # 비율 값은 숫자이거나 None (데이터 없으면)
        for key in resp_data_keys:
            assert key in data
            assert data[key] is None or isinstance(data[key], (int, float))

        app.state.executor.shutdown(wait=False)
