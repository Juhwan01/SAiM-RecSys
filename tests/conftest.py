"""공통 fixtures — 모든 테스트 서브디렉토리에서 자동 로드."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from httpx import ASGITransport, AsyncClient

from api.dependencies import get_db_session, get_engine, get_redis
from tests.helpers import FakeEngine, make_settings


# ── App & Client ──


@pytest.fixture
def fake_engine():
    return FakeEngine()


@pytest.fixture
def app():
    from api.main import create_app

    application = create_app()
    yield application
    application.dependency_overrides.clear()


async def _no_db():
    yield None


@pytest.fixture
async def client(app, fake_engine):
    """엔진/Redis/DB 모두 모킹된 async test client."""
    app.dependency_overrides[get_engine] = lambda: fake_engine
    app.dependency_overrides[get_redis] = lambda: None
    app.dependency_overrides[get_db_session] = _no_db

    app.state.settings = make_settings()
    app.state.executor = ThreadPoolExecutor(max_workers=1)
    app.state.engine = fake_engine
    app.state.redis = None
    app.state.db_session_factory = None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.state.executor.shutdown(wait=False)


# ── Sample Payloads ──


@pytest.fixture
def valid_user() -> dict:
    """유효한 UserContext payload."""
    return {
        "user_id": 42,
        "gender": "M",
        "age": 30,
        "weight_kg": 75.0,
        "body_fat_pct": 18.0,
        "cluster_id": 2,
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
    }


@pytest.fixture
def injured_user() -> dict:
    """부상 유저 payload (허리 + 무릎)."""
    return {
        "user_id": 99,
        "gender": "F",
        "age": 55,
        "weight_kg": 62.0,
        "body_fat_pct": 30.0,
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
        "avg_rpe": 4.5,
        "effective_volume": 20.0,
        "completion_rate": 0.6,
        "split_pattern": "full_body",
    }


@pytest.fixture
def valid_recommend_payload(valid_user) -> dict:
    return {
        "user": valid_user,
        "session_number": 1,
        "session_date": "2026-03-22",
    }
