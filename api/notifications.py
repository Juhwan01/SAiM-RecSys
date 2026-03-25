"""Slack Webhook 알림 — 재학습/롤백/성능 저하 통보."""

from __future__ import annotations

import logging
import time
from typing import Literal

import httpx

logger = logging.getLogger(__name__)

_LEVEL_EMOJI = {
    "info": "\u2705",      # ✅
    "warning": "\u26a0\ufe0f",  # ⚠️
    "error": "\U0001f6a8",      # 🚨
}

_TIMEOUT_SECONDS = 5

# 중복 알림 방지 — {알림 키: 마지막 전송 시각}
_sent_cache: dict[str, float] = {}
_DEDUP_INTERVAL = 3600  # 동일 알림은 1시간에 1번만


def _should_send(dedup_key: str) -> bool:
    """중복 필터: 같은 키의 알림이 1시간 이내에 보내졌으면 스킵."""
    now = time.time()
    last_sent = _sent_cache.get(dedup_key, 0)
    if now - last_sent < _DEDUP_INTERVAL:
        return False
    _sent_cache[dedup_key] = now
    return True


def _build_payload(
    text: str,
    level: Literal["info", "warning", "error"] = "info",
) -> dict:
    emoji = _LEVEL_EMOJI.get(level, "")
    return {"text": f"{emoji} *[moobean]* {text}"}


async def send_slack(
    webhook_url: str,
    text: str,
    level: Literal["info", "warning", "error"] = "info",
    dedup_key: str | None = None,
) -> None:
    """Slack Webhook 비동기 전송. 실패 시 로그만 남김."""
    if not webhook_url:
        return

    if dedup_key and not _should_send(dedup_key):
        logger.debug("Slack alert deduplicated: %s", dedup_key)
        return

    payload = _build_payload(text, level)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(webhook_url, json=payload)
            resp.raise_for_status()
    except Exception:
        logger.warning("Slack notification failed (async): %s", text[:80])


def send_slack_sync(
    webhook_url: str,
    text: str,
    level: Literal["info", "warning", "error"] = "info",
    dedup_key: str | None = None,
) -> None:
    """Slack Webhook 동기 전송 — worker에서 사용. 실패 시 로그만 남김."""
    if not webhook_url:
        return

    if dedup_key and not _should_send(dedup_key):
        logger.debug("Slack alert deduplicated: %s", dedup_key)
        return

    payload = _build_payload(text, level)
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS) as client:
            resp = client.post(webhook_url, json=payload)
            resp.raise_for_status()
    except Exception:
        logger.warning("Slack notification failed (sync): %s", text[:80])
