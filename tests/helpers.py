"""테스트 공통 헬퍼 — conftest.py에서 분리된 재사용 가능 클래스/함수."""

from __future__ import annotations

from api.config import Settings


class FakeEngine:
    """테스트용 경량 엔진 — 실제 모델 없이 BaseEngine 프로토콜 충족."""

    exercise_ids: list[str] = [
        "EX01", "EX02", "EX03", "EX04", "EX05",
        "EX06", "EX07", "EX08", "EX09", "EX10",
    ]

    def predict(self, user: dict) -> dict[str, float]:
        return {eid: 1.0 / (i + 1) for i, eid in enumerate(self.exercise_ids)}

    def recommend_session(
        self,
        user: dict,
        session_number: int = 1,
        session_date: str = "2026-01-05",
        seed: int | None = None,
    ) -> dict:
        return {
            "session_index": session_number,
            "date": session_date,
            "completed": False,
            "exercises": [
                {
                    "exercise": "Barbell Back Squat",
                    "exercise_id": "EX01",
                    "order": 1,
                    "sets": [
                        {"set_no": 1, "label": "warm_up", "reps": 10, "rpe": 5.0, "rest_sec": 60},
                        {"set_no": 2, "label": "working", "reps": 6, "rpe": 7.5, "rest_sec": 120},
                    ],
                    "rest_sec": 120,
                },
                {
                    "exercise": "Leg Press",
                    "exercise_id": "EX02",
                    "order": 2,
                    "sets": [
                        {"set_no": 1, "label": "working", "reps": 8, "rpe": 7.0, "rest_sec": 90},
                    ],
                    "rest_sec": 90,
                },
            ],
        }


def make_settings(**overrides) -> Settings:
    """테스트용 Settings 인스턴스 생성."""
    defaults = {
        "model_path": "fake.pkl",
        "catalog_dir": "data",
        "model_version": "test_v1",
        "host": "0.0.0.0",
        "port": 8000,
        "inference_workers": 1,
        "redis_url": "",
        "cache_ttl_seconds": 300,
        "database_url": "",
        "db_pool_size": 5,
        "db_max_overflow": 10,
        "admin_api_key": "",
    }
    defaults.update(overrides)
    return Settings(**defaults)
