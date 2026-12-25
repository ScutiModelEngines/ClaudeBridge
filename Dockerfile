# The server version: the bridge, Claude Code and Codex CLI in one container. See docs/server.md.
FROM python:3.12-slim AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_NO_CACHE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM node:24-slim AS node
RUN npm install --global @anthropic-ai/claude-code@2.1.348 @openai/codex@0.167.0

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep openssh-client curl && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
# The whole folder: a single copied link would become the file it points to.
COPY --from=node /usr/local/bin/ /usr/local/bin/
WORKDIR /app
COPY --from=python /app/.venv ./.venv
COPY pyproject.toml providers.json models.default.json claude-models.default.json ./
COPY src ./src
COPY mods/session-guard ./mods/session-guard
COPY web ./web
# The app saves these two beside itself; the links keep them in the data folder.
RUN ln -s /data/config/models.json models.json && ln -s /data/config/claude-models.json claude-models.json \
    && printf /projects > .defaultfolder \
    && useradd --uid 1000 --home-dir /data/home --no-create-home --shell /bin/bash bridge
ENV BRIDGE_SERVER=1 HOME=/data/home CODEX_HOME=/data/home/.claude-bridge PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DISABLE_AUTOUPDATER=1 PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin
USER bridge
EXPOSE 29654
HEALTHCHECK --interval=30s --timeout=6s CMD ["curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:29654/health"]
CMD ["python", "-m", "src.run"]
