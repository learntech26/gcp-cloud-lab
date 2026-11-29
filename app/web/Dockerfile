# Static SPA served by unprivileged nginx on :8080.
# /api/* is proxied to API_UPSTREAM (or route /api straight to the backend at your ingress/LB).
FROM nginxinc/nginx-unprivileged:1.27-alpine
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$GIT_SHA
ENV API_UPSTREAM=http://backend:8080 \
    AUTH_MODE=header
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY public/ /usr/share/nginx/html/
EXPOSE 8080
