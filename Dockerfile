FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements-api.txt ./
RUN python -m pip install --no-cache-dir -r requirements-api.txt

COPY config ./config
COPY outputs/answer_table.csv ./outputs/answer_table.csv
COPY sql ./sql
COPY src ./src

EXPOSE 8000
CMD ["sh", "-c", "python -m src.analytics.ensure_warehouse && exec uvicorn src.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
