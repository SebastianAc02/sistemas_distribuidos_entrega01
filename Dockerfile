# Stage 1: build frontend (static copy — no build tool needed)
FROM node:20-alpine AS frontend
WORKDIR /frontend
COPY frontend/ .

# Stage 2: production app
FROM python:3.11-slim AS app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY --from=frontend /frontend/ ./frontend/

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
