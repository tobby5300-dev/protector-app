# protector-app v2 — Flask + SQLite 3포털 (보호자·매니저·관리자)
# 어디서나 동일하게 실행:  docker build -t protector-app . && docker run -p 8000:8000 -v protector-data:/data protector-app
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000 \
    PROTECTOR_DB=/data/protector.db \
    PROTECTOR_UPLOAD_DIR=/data/uploads \
    PROTECTOR_DEMO_MODE=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 protector \
    && mkdir -p /data/uploads \
    && chown -R protector:protector /data /app

COPY --chown=protector:protector . .

USER protector
EXPOSE 8000
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8000'), timeout=3).status == 200 else 1)"

# SQLite 동시성(동시 수락 등)을 고려해 스레드 워커 사용
CMD ["sh", "-c", "gunicorn app:app --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 60"]
