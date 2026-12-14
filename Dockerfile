FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PUPPETEER_SKIP_DOWNLOAD=true

RUN apt-get update \
    && apt-get install --no-install-recommends -y \
        ca-certificates \
        chromium \
        fonts-liberation \
        graphviz \
        nodejs \
        npm \
        openjdk-17-jre-headless \
        plantuml \
    && rm -rf /var/lib/apt/lists/*

RUN npm install --global --omit=dev --prefix /opt/mermaid \
        @mermaid-js/mermaid-cli@11.17.0

RUN mkdir -p /etc/mermaid
COPY docker/mmdc /usr/local/bin/mmdc
COPY docker/puppeteer-config.json /etc/mermaid/puppeteer.json
RUN chmod 0755 /usr/local/bin/mmdc

WORKDIR /opt/shacl2md
COPY pyproject.toml uv.lock README.md ./
COPY shacl2md ./shacl2md
RUN uv sync --frozen --no-dev

ENV PATH="/opt/shacl2md/.venv/bin:${PATH}"
WORKDIR /workspace

ENTRYPOINT ["shacl2md"]
CMD ["--help"]
