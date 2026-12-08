# syntax=docker/dockerfile:1
FROM rust:1.99-bookworm AS build
WORKDIR /source
COPY runtime/rust ./runtime/rust
RUN cargo build --manifest-path runtime/rust/Cargo.toml --locked --release --package datapath-form-api --package datapath-extract

FROM debian:bookworm-slim
LABEL org.opencontainers.image.licenses="Elastic-2.0"
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tzdata wget \
    && rm -rf /var/lib/apt/lists/*
ENV PORT=3000
WORKDIR /app
COPY --from=build /source/runtime/rust/target/release/datapath-form-api /usr/local/bin/datapath-form-api
COPY --from=build /source/runtime/rust/target/release/datapath-extract /usr/local/bin/datapath-extract
COPY LICENSE /usr/share/licenses/datapath/ELASTIC-LICENSE-2.0.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/THIRD_PARTY_NOTICES.md
EXPOSE 3000
CMD ["datapath-form-api"]
