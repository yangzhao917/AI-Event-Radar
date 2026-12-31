FROM python:3.12-slim

WORKDIR /app
COPY requirements-web.txt ./
RUN pip install --no-cache-dir -r requirements-web.txt
COPY . .

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RADAR_DATA=/var/lib/ai-event-radar
VOLUME ["/var/lib/ai-event-radar"]
EXPOSE 8765

CMD ["python", "-m", "gunicorn", "--bind", "0.0.0.0:8765", "--workers", "1", "--threads", "6", "--timeout", "80", "scripts.webapp:create_app()"]
