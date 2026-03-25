"""앱 설정 — 환경변수 + .env 파일에서 로드."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """MOOBEAN_ 접두사 환경변수에서 설정을 읽는다."""

    model_config = SettingsConfigDict(
        env_prefix="MOOBEAN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── 모델 / 데이터 ──
    engine_type: str = "linucb"
    model_path: str = "model/artifacts/exercise_bandit_model.pkl"
    catalog_dir: str = "data"
    model_version: str = "v2_20260322"

    # ── 서버 ──
    host: str = "0.0.0.0"
    port: int = 8000
    inference_workers: int = 4

    # ── Redis ──
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 300  # 5분

    # ── DB ──
    database_url: str = ""
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # ── 보안 ──
    admin_api_key: str = ""  # 빈 문자열 = 인증 스킵 (개발 모드)

    # ── 알림 ──
    slack_webhook_url: str = ""  # 빈 문자열 = Slack 알림 비활성

    # ── MLflow ──
    mlflow_tracking_uri: str = ""  # 빈 문자열 = MLflow 비활성, 파일 모드
    mlflow_experiment_name: str = "moobean-exercise-bandit"
