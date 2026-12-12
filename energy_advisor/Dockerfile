ARG BUILD_FROM
FROM ${BUILD_FROM}
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-aiohttp curl ca-certificates jq \
    && rm -rf /var/lib/apt/lists/*
# Claude Code native binary (Debian 10+ supported)
RUN curl -fsSL https://claude.ai/install.sh | bash && ln -sf /root/.local/bin/claude /usr/local/bin/claude && claude --version
ENV DISABLE_AUTOUPDATER=1
COPY advisor.py run.sh /
RUN chmod +x /run.sh
CMD ["/run.sh"]
