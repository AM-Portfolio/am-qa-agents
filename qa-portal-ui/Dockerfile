# Static Flutter web portal — independent of am-qa-agents Python image.
# Build context: qa-portal-ui/ (expects build/web already present).
#
#   flutter build web --release --base-href=/qa/ui/ --dart-define=API_BASE=/qa --dart-define=ROOT_PATH=/qa
#   docker build -t ghcr.io/am-portfolio/am-qa-agents/am-qa-portal-ui:local qa-portal-ui

FROM nginx:1.27-alpine

LABEL org.opencontainers.image.source="https://github.com/AM-Portfolio/am-qa-agents"
LABEL org.opencontainers.image.title="am-qa-portal-ui"

ARG BUILD_ID=""
COPY nginx.conf /etc/nginx/conf.d/default.conf
# Serve under /qa/ui/ to match --base-href=/qa/ui/
COPY build/web /usr/share/nginx/html/qa/ui
RUN id="${BUILD_ID:-$(date +%s)}" \
 && sed -i "s/__QA_PORTAL_BUILD_ID__/${id}/g" \
    /usr/share/nginx/html/qa/ui/index.html \
    /usr/share/nginx/html/qa/ui/flutter_bootstrap.js

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/ || exit 1
