# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim AS build
RUN corepack enable
WORKDIR /source
COPY runtime/frontend/package.json runtime/frontend/pnpm-lock.yaml runtime/frontend/pnpm-workspace.yaml runtime/frontend/tsconfig.base.json ./
COPY runtime/frontend/apps/form-api ./apps/form-api
RUN pnpm install --frozen-lockfile
RUN pnpm --filter @datapath/form-api build
RUN pnpm --filter @datapath/form-api deploy --prod /release

FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.licenses="Elastic-2.0"
ENV NODE_ENV=production PORT=3000 \
    PIP_NO_CACHE_DIR=1 \
    DOCLING_ARTIFACTS_PATH=/opt/docling-models
WORKDIR /app
COPY --from=node:22-bookworm-slim /usr/local/ /usr/local/
RUN apt-get update \
    && apt-get install --no-install-recommends -y wget \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir \
      --index-url https://download.pytorch.org/whl/cpu \
      torch==2.7.1 torchvision==0.22.1 \
    && pip install --no-cache-dir docling==2.70.0 onnxruntime==1.23.2 \
    && docling-tools models download --output-dir "$DOCLING_ARTIFACTS_PATH"
COPY --from=build /release ./
COPY runtime/frontend/apps/form-api/docling_parser.py ./docling_parser.py
COPY LICENSE /usr/share/licenses/datapath/ELASTIC-LICENSE-2.0.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/THIRD_PARTY_NOTICES.md
EXPOSE 3000
CMD ["node", "dist/server.js"]
