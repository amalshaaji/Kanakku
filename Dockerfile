FROM node:22-bookworm-slim AS assets
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --include=dev --ignore-scripts
COPY assets ./assets
COPY templates ./templates
COPY apps ./apps
COPY static ./static
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production \
    PORT=10000 \
    XDG_CACHE_HOME=/tmp/cache
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app
COPY requirements.runtime.lock ./
RUN python -m pip install -r requirements.runtime.lock
COPY manage.py gunicorn.conf.py ./
COPY config ./config
COPY apps ./apps
COPY templates ./templates
COPY scripts/render_start.py ./scripts/render_start.py
COPY --from=assets /build/static ./static
RUN DJANGO_SETTINGS_MODULE=config.settings.build python manage.py collectstatic --noinput \
    && python -c "from weasyprint import HTML; assert HTML(string='<p>Invoice runtime check</p>').write_pdf().startswith(b'%PDF')"
USER app
EXPOSE 10000
# Reuse the existing serialized release checks and migration lock.
CMD ["python", "scripts/render_start.py"]
