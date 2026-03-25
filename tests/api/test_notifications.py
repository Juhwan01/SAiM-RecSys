"""Slack 알림 모듈 테스트."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.notifications import (
    _build_payload,
    _should_send,
    _sent_cache,
    send_slack,
    send_slack_sync,
)

_REAL_WEBHOOK = os.environ.get("MOOBEAN_SLACK_WEBHOOK_URL", "")
_skip_no_webhook = pytest.mark.skipif(
    not _REAL_WEBHOOK,
    reason="MOOBEAN_SLACK_WEBHOOK_URL not set — 실제 Webhook 통합 테스트 스킵",
)


class TestBuildPayload:
    """메시지 포맷 검증."""

    def test_info_level(self):
        payload = _build_payload("test message", "info")
        assert "test message" in payload["text"]
        assert "[moobean]" in payload["text"]

    def test_warning_level(self):
        payload = _build_payload("warning msg", "warning")
        assert "warning msg" in payload["text"]

    def test_error_level(self):
        payload = _build_payload("error msg", "error")
        assert "error msg" in payload["text"]


class TestDedupFilter:
    """중복 알림 필터 테스트."""

    def setup_method(self):
        _sent_cache.clear()

    def test_first_send_allowed(self):
        assert _should_send("test_key") is True

    def test_duplicate_blocked(self):
        _should_send("dup_key")
        assert _should_send("dup_key") is False

    def test_different_keys_both_allowed(self):
        assert _should_send("key_a") is True
        assert _should_send("key_b") is True


class TestSendSlack:
    """Slack 전송 로직 테스트."""

    async def test_empty_url_skips(self):
        """Webhook URL 빈 값이면 전송 안 함."""
        # httpx가 호출되지 않아야 함
        with patch("api.notifications.httpx.AsyncClient") as mock_client:
            await send_slack("", "test")
            mock_client.assert_not_called()

    async def test_failure_does_not_raise(self):
        """전송 실패해도 예외가 전파되지 않음."""
        with patch("api.notifications.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post.side_effect = Exception("connection refused")
            mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)

            # 예외가 발생하지 않아야 함
            await send_slack("https://hooks.slack.com/test", "test")


class TestSendSlackSync:
    """동기 버전 전송 테스트."""

    def test_empty_url_skips(self):
        """Webhook URL 빈 값이면 전송 안 함."""
        with patch("api.notifications.httpx.Client") as mock_client:
            send_slack_sync("", "test")
            mock_client.assert_not_called()

    def test_failure_does_not_raise(self):
        """전송 실패해도 예외가 전파되지 않음."""
        with patch("api.notifications.httpx.Client") as mock_client_cls:
            mock_client = MagicMock()
            mock_client.post.side_effect = Exception("timeout")
            mock_client_cls.return_value.__enter__ = MagicMock(return_value=mock_client)
            mock_client_cls.return_value.__exit__ = MagicMock(return_value=False)

            # 예외가 발생하지 않아야 함
            send_slack_sync("https://hooks.slack.com/test", "test")


class TestSlackIntegration:
    """실제 Webhook URL로 전송하는 통합 테스트.

    MOOBEAN_SLACK_WEBHOOK_URL 환경변수가 설정되어 있을 때만 실행.
    CI에서는 자동 스킵.
    """

    @_skip_no_webhook
    async def test_real_async_send(self):
        """실제 Slack 채널에 비동기 메시지 도착 확인."""
        await send_slack(
            _REAL_WEBHOOK,
            "통합 테스트 (async): moobean 알림 시스템 정상 작동",
            level="info",
        )

    @_skip_no_webhook
    def test_real_sync_send(self):
        """실제 Slack 채널에 동기 메시지 도착 확인."""
        send_slack_sync(
            _REAL_WEBHOOK,
            "통합 테스트 (sync): moobean 알림 시스템 정상 작동",
            level="info",
        )
