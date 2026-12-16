# Kruggar Core image: one image, two roles (KRUGGAR_ROLE=api | worker | all).
# Built for linux/amd64 (Cloudflare Containers runs amd64).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Dependencies first, for layer caching.
COPY pyproject.toml ./
RUN mkdir kruggar && touch kruggar/__init__.py && pip install . && rm -rf kruggar build *.egg-info

COPY kruggar ./kruggar
COPY migrations ./migrations
COPY alembic.ini docker-entrypoint.sh ./
RUN pip install --no-deps . && chmod +x docker-entrypoint.sh \
 && useradd --system --uid 10001 kruggar
USER kruggar

ENV KRUGGAR_ROLE=api PORT=8000
EXPOSE 8000
ENTRYPOINT ["./docker-entrypoint.sh"]
