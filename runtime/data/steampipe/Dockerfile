FROM debian:bookworm-slim@sha256:7c7b2c966bc9ee8cedfeef67e0e279108992c77681fa595db4a9d65c06ccc587

LABEL org.opencontainers.image.licenses="Elastic-2.0 AND AGPL-3.0-only"

ARG TARGETARCH

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gosu postgresql-client python3 \
    && rm -rf /var/lib/apt/lists/*

RUN case "$TARGETARCH" in \
      arm64) digest=641b1d7a112ce75cdae130c71886ce29992506e2b00180ac6c2e5c985fc56f31 ;; \
      amd64) digest=d61ddd2acbfcaf420c712c76f4a5d3741223660c193f7baf3dc3c7f0f388c16e ;; \
      *) echo "Unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac \
    && curl -fsSL "https://github.com/turbot/steampipe/releases/download/v2.4.7/steampipe_linux_${TARGETARCH}.tar.gz" -o /tmp/steampipe.tar.gz \
    && echo "$digest  /tmp/steampipe.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/steampipe.tar.gz -C /usr/local/bin steampipe \
    && rm /tmp/steampipe.tar.gz

RUN install -d /usr/share/licenses/steampipe \
    && curl -fsSL "https://raw.githubusercontent.com/turbot/steampipe/v2.4.7/LICENSE" -o /usr/share/licenses/steampipe/AGPL-3.0.txt \
    && echo "8486a10c4393cee1c25392769ddd3b2d6c242d6ec7928e1414efff7dfb2f07ef  /usr/share/licenses/steampipe/AGPL-3.0.txt" | sha256sum -c - \
    && printf '%s\n' \
      'Steampipe 2.4.7 corresponding source:' \
      'https://github.com/turbot/steampipe/tree/v2.4.7' \
      > /usr/share/licenses/steampipe/SOURCE.txt

RUN useradd --create-home --uid 9193 --shell /bin/sh steampipe
RUN install -d -o steampipe -g steampipe /home/steampipe/.steampipe/config /home/steampipe/.steampipe/plugins \
    && chown steampipe:steampipe /home/steampipe/.steampipe

COPY runtime/data/steampipe/entrypoint.sh /usr/local/bin/datapath-steampipe
COPY LICENSE /usr/share/licenses/datapath/ELASTIC-LICENSE-2.0.txt
COPY THIRD_PARTY_NOTICES.md /usr/share/licenses/datapath/THIRD_PARTY_NOTICES.md
RUN chmod 755 /usr/local/bin/datapath-steampipe

WORKDIR /home/steampipe
ENV STEAMPIPE_TELEMETRY=none STEAMPIPE_UPDATE_CHECK=false STEAMPIPE_LOG_LEVEL=error

ENTRYPOINT ["/usr/local/bin/datapath-steampipe"]
