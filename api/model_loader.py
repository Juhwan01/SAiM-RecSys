"""모델 Hot-Reload — 새 모델 로드 후 엔진 교체."""

from __future__ import annotations

import asyncio
import logging

from api.engine_factory import create_engine

logger = logging.getLogger(__name__)

_reload_lock = asyncio.Lock()


async def hot_reload(app_state, engine_type: str, model_path: str, catalog_dir: str) -> str:
    """Lock 안에서 새 엔진을 생성하고 app.state.engine을 교체.

    asyncio.Lock을 사용하여 이벤트 루프 블로킹을 방지한다.
    엔진 생성(CPU-bound)은 run_in_executor로 오프로드한다.

    Returns:
        새 모델 경로 문자열 (확인용).
    """
    async with _reload_lock:
        loop = asyncio.get_running_loop()
        new_engine = await loop.run_in_executor(
            None,
            create_engine,
            engine_type,
            model_path,
            catalog_dir,
        )
        app_state.engine = new_engine
        logger.info("Model hot-reloaded from %s", model_path)
        return model_path
