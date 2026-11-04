# Job Profile Management System - production image (Linux).
#   docker build -t jpms .
# Needs a PostgreSQL database: see docker-compose.yml.
FROM node:20-slim AS ui
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend backend
COPY --from=ui /app/frontend/dist frontend/dist
WORKDIR /app/backend
RUN useradd --system --uid 10001 jpms && chown -R jpms /app
USER jpms
EXPOSE 8000
# WORKERS = number of server processes (each keeps its own database connection pool)
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS:-4} --proxy-headers --forwarded-allow-ips='*'"]
