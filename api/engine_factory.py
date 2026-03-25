"""엔진 팩토리 — config 기반으로 적절한 추천 엔진을 생성한다."""

from __future__ import annotations

from model.serving.engine_base import BaseEngine

_ENGINE_REGISTRY: dict[str, type] = {}


def register_engine(name: str, cls: type) -> None:
    """엔진 클래스를 레지스트리에 등록한다."""
    _ENGINE_REGISTRY[name] = cls


def create_engine(engine_type: str, model_path: str, catalog_dir: str) -> BaseEngine:
    """설정에 따라 적절한 엔진 인스턴스를 생성한다.

    Args:
        engine_type: 엔진 타입 (e.g., "linucb").
        model_path: 모델 아티팩트 경로.
        catalog_dir: 카탈로그 디렉토리 경로.

    Returns:
        BaseEngine Protocol을 만족하는 엔진 인스턴스.
    """
    if engine_type not in _ENGINE_REGISTRY:
        _register_builtins()

    cls = _ENGINE_REGISTRY.get(engine_type)
    if cls is None:
        available = ", ".join(sorted(_ENGINE_REGISTRY.keys()))
        raise ValueError(f"Unknown engine_type: {engine_type!r}. Available: {available}")

    engine = cls(model_path=model_path, catalog_dir=catalog_dir)
    if not isinstance(engine, BaseEngine):
        raise TypeError(
            f"Engine {cls.__name__} does not satisfy BaseEngine protocol. "
            f"Required: exercise_ids, predict(), recommend_session()"
        )
    return engine


def _register_builtins() -> None:
    """빌트인 엔진을 lazy 등록한다."""
    if "linucb" not in _ENGINE_REGISTRY:
        from model.serving.inference import ExerciseBanditEngine
        register_engine("linucb", ExerciseBanditEngine)
