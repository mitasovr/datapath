# syntax=docker/dockerfile:1
FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /source
COPY runtime/frontend/package.json runtime/frontend/pnpm-lock.yaml runtime/frontend/pnpm-workspace.yaml runtime/frontend/tsconfig.base.json ./
COPY runtime/frontend/apps/sqlite-connector ./apps/sqlite-connector
COPY runtime/frontend/patches ./patches
RUN pnpm install --frozen-lockfile
RUN pnpm --filter @datapath/sqlite-connector build
RUN pnpm --filter @datapath/sqlite-connector deploy --prod /release

FROM node:22-alpine
LABEL org.opencontainers.image.licenses="Elastic-2.0"
ENV NODE_ENV=production PORT=3000
WORKDIR /app
COPY --from=build /release ./
COPY LICENSE /usr/share/licenses/datapath/ELASTIC-LICENSE-2.0.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/THIRD_PARTY_NOTICES.md
EXPOSE 3000
CMD ["node", "dist/server.js"]
