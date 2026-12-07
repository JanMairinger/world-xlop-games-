FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/backend
WORKDIR /app
COPY backend/requirements.txt /tmp/xlop-requirements.txt
RUN pip install --no-cache-dir -r /tmp/xlop-requirements.txt \
    && groupadd -g 10001 xlop && useradd --system -u 10001 -g xlop xlop
COPY backend/world /app/backend/world
COPY shared/world.json /app/shared/world.json
# Restrictive checkout modes must not lock UID 10001 out of built artifacts.
RUN find /app/backend /app/shared -type d -exec chmod 0755 {} + \
    && find /app/backend /app/shared -type f -exec chmod 0644 {} +
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "world.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--ws", "websockets", "--ws-max-size", "4096", "--ws-max-queue", "8", "--ws-per-message-deflate", "false", "--limit-concurrency", "128"]
