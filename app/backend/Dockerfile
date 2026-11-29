# syntax=docker/dockerfile:1
# One image, two roles:
#   API:    default CMD (uvicorn on :8080)
#   Worker: command override  ["python", "-m", "app.worker"]
#   Jobs:   command override  ["python", "-m", "app.jobs", "<job-name>"]   (Kubernetes CronJob)
FROM python:3.12-slim AS build
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$GIT_SHA
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=$GIT_SHA \
    LOCAL_STORAGE_DIR=/data
RUN groupadd -g 10001 app && useradd -u 10001 -g app -s /usr/sbin/nologin -M app \
 && mkdir -p /data && chown 10001:10001 /data
WORKDIR /srv
COPY --from=build /install /usr/local
COPY app ./app
USER 10001
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
