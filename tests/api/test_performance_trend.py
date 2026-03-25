"""GET /admin/performance-trend 엔드포인트 테스트."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from api.dependencies import get_db_session, get_engine, get_redis
from tests.helpers import FakeEngine, make_settings


class TestPerformanceTrendEndpoint:
    """성능 트렌드 API 테스트."""

    async def test_no_db_returns_503(self, client):
        """DB 미설정 → 503."""
        resp = await client.get("/admin/performance-trend")
        assert resp.status_code == 503

    async def test_response_structure_with_db(self, app, fake_engine):
        """DB 있을 때 응답 구조 검증 (빈 데이터)."""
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

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            with (
                patch(
                    "api.routes.metrics.repo.get_feedback_trend",
                    new_callable=AsyncMock,
                    return_value=[],
                ),
                patch(
                    "api.routes.metrics.repo.get_feedback_by_model_version",
                    new_callable=AsyncMock,
                    return_value={},
                ),
            ):
                resp = await ac.get("/admin/performance-trend")

        assert resp.status_code == 200
        data = resp.json()
        assert "period" in data
        assert "trend" in data
        assert "by_model_version" in data
        assert "alerts" in data
        assert data["period"]["bucket"] == "day"
        assert isinstance(data["trend"], list)
        assert isinstance(data["alerts"], list)

        app.state.executor.shutdown(wait=False)

    async def test_custom_query_params(self, app, fake_engine):
        """days=7, bucket=week 쿼리 파라미터."""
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

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            with (
                patch(
                    "api.routes.metrics.repo.get_feedback_trend",
                    new_callable=AsyncMock,
                    return_value=[],
                ) as mock_trend,
                patch(
                    "api.routes.metrics.repo.get_feedback_by_model_version",
                    new_callable=AsyncMock,
                    return_value={},
                ),
            ):
                resp = await ac.get("/admin/performance-trend?days=7&bucket=week")

        assert resp.status_code == 200
        assert resp.json()["period"]["bucket"] == "week"
        mock_trend.assert_called_once_with(mock_db, days=7, bucket="week")

        app.state.executor.shutdown(wait=False)

    async def test_days_out_of_range(self, app, fake_engine):
        """days > 90 → 422."""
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

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/admin/performance-trend?days=100")

        assert resp.status_code == 422

        app.state.executor.shutdown(wait=False)

    async def test_invalid_bucket(self, app, fake_engine):
        """bucket=month → 422."""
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

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/admin/performance-trend?bucket=month")

        assert resp.status_code == 422

        app.state.executor.shutdown(wait=False)


class TestAlertComputation:
    """알림 규칙 단위 테스트."""

    def test_no_data_alerts_no_feedback(self):
        from api.routes.metrics import _compute_alerts

        alerts = _compute_alerts([])
        assert "no_recent_feedback" in alerts

    def test_no_alerts_when_stable(self):
        from api.routes.metrics import _compute_alerts
        from datetime import datetime, timedelta, timezone

        today = datetime.now(timezone.utc)
        trend = [
            {
                "date": (today - timedelta(days=i)).strftime("%Y-%m-%d"),
                "feedback_count": 10,
                "session_completion_rate": 0.80,
            }
            for i in range(14)
        ]
        alerts = _compute_alerts(trend)
        assert alerts == []
