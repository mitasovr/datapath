FROM rust:1.99-bookworm AS build
ARG TARGETARCH
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends libclang-dev && rm -rf /var/lib/apt/lists/*
RUN set -eu; case "$TARGETARCH" in \
    amd64) cli=b676268be4d39e4e41a904442c9796c9914e645cc085c7505f048f2c992b5eca; sdk=e25502612fed533a243b61f23a2a574daad030e7e88906222a5f0ab30d06769e ;; \
    arm64) cli=84e37891fcc45c887e30220f51a4914995cd8174139e87f8efd311ac83c956a7; sdk=811e8b4d0226f5e531f583aadc798070ffb33b350e3823be563a2ebeb2c68593 ;; \
    *) exit 1 ;; esac; \
    mkdir /sdk; cd /sdk; for asset in cli shared-libs; do \
    curl -fsSL --retry 3 "https://github.com/duckdb/duckdb/releases/download/v2.0.1/duckdb-$asset-linux-$TARGETARCH.tar.gz" -o "$asset.tgz"; done; \
    echo "$cli  cli.tgz" | sha256sum -c -; echo "$sdk  shared-libs.tgz" | sha256sum -c -; \
    tar xzf cli.tgz; tar xzf shared-libs.tgz
ENV DUCKDB=/sdk/duckdb DUCKDB_INCLUDE=/sdk
COPY runtime/duckdb-rest/ ./
RUN cargo build --locked --release && target/release/package && cargo test --release --locked --test extension --bin query

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates wget && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir dbt-core==1.11.17 dbt-duckdb==1.12.0 duckdb==2.0.1
COPY runtime/data/scripts/dbt_storage.py /app/scripts/dbt_storage.py
COPY runtime/data/dbt_packages /app/dbt_packages
COPY --from=build /sdk/libduckdb.so /sdk/libduckdb.so
COPY --from=build /build/target/release/rest_setup /app/bin/rest_setup
COPY --from=build /build/target/release/query /app/bin/query
COPY --from=build /build/target/rest.duckdb_extension /app/rest.duckdb_extension
COPY LICENSE THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/
ENV HOME=/tmp USER=datapath
USER 65534:65534
RUN echo '[{"id":1}]' | /app/bin/query infer
CMD ["/app/bin/query", "serve"]
