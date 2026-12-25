# One same-origin production image, no database or credentials in the build.
FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json frontend/postcss.config.cjs frontend/tailwind.config.cjs ./
COPY frontend/src ./src
COPY frontend/public ./public
COPY frontend/tests ./tests
ENV VITE_API_BASE_URL=""
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVE_FRONTEND=true FRONTEND_DIR=/app/ui APP_ENV=production ALLOWED_ORIGINS="" ENABLE_RECOVERY_WORKER=true
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --create-home --uid 10001 appuser
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini .
COPY --from=ui /ui/dist ./ui
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=8s --start-period=90s --retries=3 CMD ["python","-c","import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health/ready',timeout=6).read()"]
CMD ["python", "-m", "app.deploy"]
