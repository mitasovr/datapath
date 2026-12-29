# syntax=docker/dockerfile:1
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /source
COPY runtime/frontend/package.json runtime/frontend/pnpm-lock.yaml runtime/frontend/pnpm-workspace.yaml runtime/frontend/tsconfig.base.json ./
COPY runtime/frontend/apps/web ./apps/web
COPY runtime/frontend/packages ./packages
COPY runtime/contracts/schemas/resource.schema.json /contracts/schemas/resource.schema.json
COPY runtime/frontend/patches ./patches
RUN pnpm install --frozen-lockfile
RUN pnpm --filter @datapath/web build

FROM nginx:1.28.3-alpine@sha256:a8b39bd9cf0f83869a2162827a0caf6137ddf759d50a171451b335cecc87d236
LABEL org.opencontainers.image.licenses="Elastic-2.0"
ENV NGINX_ENVSUBST_FILTER=^DATAPATH_BASE_PATH$
COPY runtime/frontend/apps/web/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /source/apps/web/dist /usr/share/nginx/html
COPY LICENSE /usr/share/licenses/datapath/ELASTIC-LICENSE-2.0.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/THIRD_PARTY_NOTICES.md
RUN mkdir -p /usr/share/nginx/html/runtime/resources
EXPOSE 8080
