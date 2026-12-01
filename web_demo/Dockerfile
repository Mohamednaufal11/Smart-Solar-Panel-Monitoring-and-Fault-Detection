FROM node:22-alpine AS frontend-build

WORKDIR /app/web_demo/frontend
COPY web_demo/frontend/package.json web_demo/frontend/package-lock.json ./
RUN npm ci
COPY web_demo/frontend/ ./
RUN npm run build

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY web_demo/backend/requirements.txt /app/web_demo/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/web_demo/backend/requirements.txt

COPY database /app/database
COPY data/solar_dataset.csv /app/data/solar_dataset.csv
COPY data/previous_month.csv /app/data/previous_month.csv
COPY data/previous_month.metadata.json /app/data/previous_month.metadata.json
COPY machine_learning /app/machine_learning
COPY models /app/models
COPY simulation /app/simulation
COPY weather /app/weather
COPY web_demo/backend /app/web_demo/backend
COPY --from=frontend-build /app/web_demo/frontend/dist /app/web_demo/frontend/dist

RUN mkdir -p /app/web_demo/data
WORKDIR /app/web_demo
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.solar_web.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
