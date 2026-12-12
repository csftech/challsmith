FROM python:3.15-alpine AS base
# Nexus build secrets (optional, see infra/compose.yaml): exist only during their RUN, never in a layer.
# NEXUS_APK is the repository root; without it apk uses the image's own repositories.
# bash: the template tests run the nginx-php-mongo health check script (a bash script).
# --no-logfile: apk 3 would write the command line, login included, to /var/log/apk.log
RUN --mount=type=secret,id=nexus_apk,env=NEXUS_APK,required=false,mode=0444 \
    set -- git docker-cli docker-cli-buildx bash; \
    if [ -z "${NEXUS_APK:-}" ]; then apk add --no-cache "$@"; \
    else v="$(cut -d. -f1,2 /etc/alpine-release)"; \
      apk add --no-cache --no-logfile --repositories-file /dev/null -X "$NEXUS_APK/v$v/main" -X "$NEXUS_APK/v$v/community" "$@"; fi
WORKDIR /app
COPY backend/requirements.txt .
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
COPY backend/alembic.ini .
COPY backend/alembic alembic
COPY backend/app app
COPY backend/templates/ /app/templates/
COPY infra/scenarios /app/scenarios

FROM base AS test
COPY backend/requirements-dev.txt .
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements-dev.txt
COPY backend/tests tests
# test_nexus checks the apk lines of this Dockerfile too
COPY backend/Dockerfile Dockerfile

FROM base AS runtime
EXPOSE 8000
# one worker: the import preview (Task 7) lives in process memory
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
