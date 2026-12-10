FROM ghcr.io/astral-sh/uv:0.12.18 AS uv
FROM python:3.12.14-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY tests/fixtures ./tests/fixtures
RUN uv sync --locked --no-dev --extra api --no-progress
ENV PATH="/app/.venv/bin:$PATH"
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s CMD ["python","-c","import urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8765/ready', timeout=2).status == 200"]
CMD ["python","-m","datapilot.api"]
