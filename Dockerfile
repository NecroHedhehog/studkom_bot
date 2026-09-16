FROM python:3.12-slim

# Не буферизуем stdout, чтобы логи сразу шли в docker logs.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Europe/Moscow

WORKDIR /app

# pytest в образе не нужен
RUN pip install --no-cache-dir "aiogram>=3.4.0" "PyYAML>=6.0"

COPY core/ core/
COPY bot/ bot/
COPY content/ content/
COPY run_bot.py .

# Непривилегированный пользователь; data/ и content/ монтируются как volume.
RUN useradd -m -u 10001 appuser && mkdir -p /app/data && chown appuser:appuser /app/data
USER appuser

CMD ["python", "-u", "run_bot.py"]
