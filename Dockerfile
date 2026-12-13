FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3

COPY --from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv

RUN python -c "from pathlib import Path; p = Path('/etc/apt/sources.list.d/debian.sources'); p.write_text(p.read_text().replace('http://deb.debian.org', 'https://deb.debian.org'))" \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=30 update \
    && apt-get install -y --no-install-recommends \
    ca-certificates fonts-liberation libasound2 libatk-bridge2.0-0 libatk1.0-0 \
    libatspi2.0-0 libcairo2 libcups2 libdbus-1-3 libdrm2 libexpat1 libgbm1 \
    libglib2.0-0 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 \
    libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    xauth xvfb \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 runner

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked
COPY game-splits-v1.json ./
COPY src/ src/
COPY tests/ tests/

ENV GGA_ROOT=/app/data/competition \
    PLAYWRIGHT_BROWSERS_PATH=/app/data/competition/kit/browsers \
    PYTHONPATH=/app/src:/app/data/competition \
    PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1

USER runner
CMD ["python", "-m", "gga.runner", "--help"]
