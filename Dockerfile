# ── API 서버 이미지 ──
# 멀티스테이지: uv로 의존성 설치 → slim 런타임 이미지
FROM python:3.12-slim AS builder

# uv 설치
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# 의존성 레이어 캐싱: pyproject.toml만 먼저 복사
COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev --extra api --no-install-project

# ── 런타임 ──
FROM python:3.12-slim

WORKDIR /app

# uv venv 복사
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

# 소스 코드
COPY api/ ./api/
COPY model/ ./model/
COPY worker/ ./worker/
COPY data/ ./data/

# 비root 유저
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

ENTRYPOINT ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
