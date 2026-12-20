# CourtBook web image: the built PWA served by unprivileged nginx on 8080, which also proxies
# /api (and the API docs) to the API so everything is same-origin (cookies + CSRF).
# Build context: frontend/. Runs as any UID with group 0 (OpenShift's restricted SCC).

FROM mirror.gcr.io/library/node:24-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Optional map tile server. Left unset, the app uses OpenStreetMap (an empty value would not).
ARG VITE_MAP_TILE_URL=""
RUN if [ -z "$VITE_MAP_TILE_URL" ]; then unset VITE_MAP_TILE_URL; fi && npm run build

FROM mirror.gcr.io/nginxinc/nginx-unprivileged:1.30-alpine
# The image renders /etc/nginx/templates/*.template with envsubst at start (API_UPSTREAM).
ENV API_UPSTREAM=http://courtbook-api:8000 \
    NGINX_ENVSUBST_FILTER=^API_UPSTREAM$
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
