# FS-SC server in one container: API + dashboard + the toolchain the generated projects need (Node, Python, git, Playwright Chromium).
# Build from the repository root:  docker build -f devops/Dockerfile -t fssc .
FROM node:22-bookworm-slim AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# git for the SCM agent; Node/npm come from the node image so generated JavaScript projects can install, build and test
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=dashboard /usr/local/bin/node /usr/local/bin/node
COPY --from=dashboard /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && python -m playwright install --with-deps chromium
COPY server/ server/
COPY agents/ agents/
COPY configs/ configs/
COPY --from=dashboard /dashboard/dist dashboard/dist
# generated projects live in /workspaces (bind mount); registry, logs and state live in /app/history (named volume)
RUN git config --system --add safe.directory '*' && mkdir -p /workspaces /app/history
ENV OBSERVER_HOST=0.0.0.0 OBSERVER_PORT=8099 AGY_PROMPT_LANG=en
EXPOSE 8099
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8099/api/server/info', timeout=3)"
CMD ["python", "-m", "server.main", "--mode", "web"]
