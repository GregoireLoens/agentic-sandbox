FROM node:24-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git ripgrep python3 make g++ \
    && rm -rf /var/lib/apt/lists/*

ARG OPENCODE_VERSION=2.5.1
RUN npm install -g "@opencode/cli@${OPENCODE_VERSION}" \
    && opencode --version && npm cache clean --force

ARG PLAYWRIGHT_VERSION=1.66.0
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN npm install --prefix /opt/pw "@playwright/test@${PLAYWRIGHT_VERSION}" \
    && /opt/pw/node_modules/.bin/playwright install --with-deps chromium --only-shell \
    && rm -rf /var/lib/apt/lists/* && npm cache clean --force
ENV HOME=/home/agent
COPY runtime/ /opt/sandbox/
WORKDIR /workspace
USER node
CMD ["sleep", "infinity"]
