FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=web /app/frontend/dist /app/frontend/dist
RUN TAXFLOW_DEBUG=1 python manage.py collectstatic --noinput
RUN adduser --disabled-password --gecos "" taxflow && chown -R taxflow:taxflow /app
USER taxflow
EXPOSE 8000
CMD ["sh","-c","python manage.py migrate --noinput && exec gunicorn taxflow.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2"]
