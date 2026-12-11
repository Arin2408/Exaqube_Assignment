# stage 1: build the console
FROM node:20-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ .
RUN npm run build

# stage 2: the allocator (serves the console too)
FROM python:3.12-slim
WORKDIR /app
COPY backend/pyproject.toml .
RUN pip install --no-cache-dir fastapi "uvicorn[standard]" "websockets>=13,<18" orjson
# the simulator's own package, copied unchanged from the official image, so the console's
# "New run" button can start a fresh simulator without Docker access (app/sim_runner.py)
COPY --from=ghcr.io/exaqube/yard-sim:1.0 /app/yard_sim /sim/yard_sim
ENV SIM_HOME=/sim
COPY backend/app ./app
COPY --from=web /web/dist ./static
ENV STATIC_DIR=/app/static DB_PATH=/data/decisions.sqlite RESULTS_DIR=/app/results PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
