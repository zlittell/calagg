FROM node:26-slim AS page
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    CALAGG_DATA=/config CALAGG_HOST=0.0.0.0 CALAGG_PORT=8000
WORKDIR /app/backend
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.lock
COPY backend/calagg ./calagg
COPY --from=page /src/dist /app/frontend/dist
# Unraid's usual owner for app data (nobody:users).
USER 99:100
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=15s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
ENTRYPOINT ["python", "-m", "calagg"]
