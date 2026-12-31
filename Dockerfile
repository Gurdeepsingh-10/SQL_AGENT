FROM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/sql-agent PORT=8000
WORKDIR /opt/sql-agent
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
RUN groupadd -r sqlagent && useradd -r -g sqlagent -d /opt/sql-agent sqlagent
COPY app/ ./app/
COPY --from=frontend /build/app/static/workspace ./app/static/workspace
RUN mkdir -p /opt/sql-agent/logs /data && chown -R sqlagent:sqlagent /opt/sql-agent /data
USER sqlagent
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health', timeout=3)"
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-access-log"]
