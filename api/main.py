"""FastAPI 앱 팩토리 — lifespan에서 모델 로드, 라우터 마운트."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.config import Settings
from api.logging_config import setup_logging
from api.middleware import RequestIDMiddleware
from api.monitoring import MODEL_VERSION_INFO
from api.rate_limit import limiter
from api.routes import admin, health, feedback, recommend, substitute
from api.routes import metrics as metrics_route

logger = logging.getLogger(__name__)


async def _model_reload_subscriber(app: FastAPI) -> None:
    """Background task: Redis에서 model-reload 알림 수신 → hot_reload 실행."""
    redis_client = app.state.redis
    if redis_client is None:
        return
    pubsub = redis_client.pubsub()
    await pubsub.subscribe("moobean:model-reload")
    try:
        async for message in pubsub.listen():
            if message["type"] != "message":
                continue
            version = message["data"]
            settings = app.state.settings
            from api.model_loader import hot_reload
            from worker.model_registry import get_version_model_path

            model_path = get_version_model_path("model/artifacts", version)
            await hot_reload(app.state, settings.engine_type, model_path, settings.catalog_dir)
            settings.model_version = version
            MODEL_VERSION_INFO.labels(version=version).set(1)
            logger.info("Hot-reloaded model to %s via pub/sub", version)
    except asyncio.CancelledError:
        await pubsub.unsubscribe("moobean:model-reload")
        await pubsub.aclose()
        raise


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """앱 시작/종료 시 리소스 관리."""
    settings = Settings()
    app.state.settings = settings
    app.state.start_time = time.time()

    # ── 로깅 ──
    setup_logging()

    # ── MLflow (활성 시에만) ──
    if settings.mlflow_tracking_uri:
        try:
            import mlflow

            mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
            mlflow.set_experiment(settings.mlflow_experiment_name)
            logger.info("MLflow tracking enabled: %s", settings.mlflow_tracking_uri)
        except Exception as exc:
            logger.warning("MLflow initialization failed, running without tracking: %s", exc)

    # ── 보안 경고 ──
    if not settings.admin_api_key:
        logger.warning("MOOBEAN_ADMIN_API_KEY is not set — admin endpoints are unprotected")

    # ── 모델 로드 ──
    from api.engine_factory import create_engine

    app.state.engine = create_engine(
        engine_type=settings.engine_type,
        model_path=settings.model_path,
        catalog_dir=settings.catalog_dir,
    )
    MODEL_VERSION_INFO.labels(version=settings.model_version).set(1)

    # ── ThreadPoolExecutor (CPU-bound 추론용) ──
    app.state.executor = ThreadPoolExecutor(
        max_workers=settings.inference_workers,
    )

    # ── Redis (연결 실패해도 앱은 기동 — 캐시 없이 동작) ──
    redis_client = None
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            redis_client = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
            )
            await redis_client.ping()
        except (ConnectionError, TimeoutError, OSError) as exc:
            logger.warning("Redis connection failed, running without cache: %s", exc)
            redis_client = None
    app.state.redis = redis_client

    # ── DB (설정이 있을 때만 연결) ──
    db_engine = None
    app.state.db_session_factory = None
    if settings.database_url:
        from api.db.session import create_engine, create_session_factory

        db_engine = create_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        app.state.db_session_factory = create_session_factory(db_engine)

    # ── 모델 Hot-Reload 구독 (Redis pub/sub) ──
    reload_task = None
    if redis_client is not None:
        reload_task = asyncio.create_task(_model_reload_subscriber(app))

    yield

    # ── 정리 ──
    if reload_task is not None:
        reload_task.cancel()
        try:
            await reload_task
        except asyncio.CancelledError:
            pass
    app.state.executor.shutdown(wait=False)
    if redis_client is not None:
        await redis_client.aclose()
    if db_engine is not None:
        await db_engine.dispose()


def create_app() -> FastAPI:
    """앱 인스턴스 생성."""
    app = FastAPI(
        title="Moobean Exercise Recommender",
        version="1.0.0",
        lifespan=lifespan,
    )

    # ── 미들웨어 ──
    app.add_middleware(RequestIDMiddleware)

    # ── Rate Limiting ──
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # ── Prometheus 자동 계측 ──
    Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        excluded_handlers=["/health", "/ready", "/metrics"],
    ).instrument(app).expose(app, endpoint="/metrics")

    # ── 라우터 ──
    app.include_router(health.router)
    app.include_router(recommend.router)
    app.include_router(feedback.router)
    app.include_router(admin.router)
    app.include_router(metrics_route.router)
    app.include_router(substitute.router)

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    settings = Settings()
    uvicorn.run("api.main:app", host=settings.host, port=settings.port, reload=True)
