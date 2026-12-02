# Hosted demo image (docs/DEPLOY.md): one container serves the built SPA and
# the API (under /api) on $PORT. No Postgres, no Ollama — the live runtime,
# PDFs and the deterministic assistant work without either. For local
# development keep using docker-compose.yml (backend/Dockerfile).

FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ENV VITE_API_BASE_URL=/api \
    VITE_ENV_LABEL="HOSTED DEMO · SIMULATED"
RUN npm run build

FROM python:3.12-slim
RUN useradd -m -u 1000 app
WORKDIR /app/backend
COPY backend/ ./
# Shipped scenario YAMLs (app/simulation/config.py::SHIPPED_SCENARIOS_DIR).
COPY simulation/ /app/simulation/
# gymnasium: app.security.policy_engine imports app.rl.env at startup; the
# rest of the `rl` extra (torch, stable-baselines3) is not needed to serve.
RUN pip install --no-cache-dir . "gymnasium>=0.29,<1.1" && mkdir -p /app/data && chown -R app /app
COPY --from=web /web/dist /app/web
USER app
ENV STATIC_DIR=/app/web \
    ENV=demo \
    DEBUG=false \
    CONSOLE_TRACING=false \
    PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
