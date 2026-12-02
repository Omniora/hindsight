# Hindsight Docker Image
# Supports building API-only, Control Plane-only, or both
#
# Composition is selected with --target, not with a build arg. Docker only builds the
# stages the chosen target depends on, so --target api-only never runs the Control Plane
# build at all:
#   standalone (default) - API + Control Plane
#   api-only             - API
#   cp-only              - Control Plane
#
# Build args:
#   INCLUDE_LOCAL_MODELS=true/false - Include local ML models for embeddings/reranking (default: true)
#                                     Set to false when using external providers (TEI, OpenAI, Cohere)
#   PRELOAD_ML_MODELS=true/false   - Pre-download ML models during build (default: true)
#                                     Only effective when INCLUDE_LOCAL_MODELS=true
#
# Examples:
#   docker build -t hindsight .                                          # Both (standalone)
#   docker build -t hindsight-api --target api-only .                    # API only
#   docker build -t hindsight-cp --target cp-only .                      # Control Plane only
#   docker build -t hindsight --build-arg PRELOAD_ML_MODELS=false .      # Skip ML model preload
#   docker build -t hindsight --build-arg INCLUDE_LOCAL_MODELS=false .   # Skip local ML deps (for external providers)

ARG PRELOAD_ML_MODELS=true
ARG INCLUDE_LOCAL_MODELS=true
# Keep the build tool stable across all Python stages.
ARG UV_VERSION=0.13.10
# Use mainland-China package mirrors by default; disable for upstream sources.
ARG USE_CN_MIRRORS=true

# =============================================================================
# Stage: API Builder
# =============================================================================
FROM crpi-evd17fzjlmaay0pd.cn-beijing.personal.cr.aliyuncs.com/lumos_diary/hindsight:python-3.11-slim AS api-builder

ARG UV_VERSION
ARG USE_CN_MIRRORS

ARG INCLUDE_LOCAL_MODELS

WORKDIR /app

# Install system dependencies and uv
# ca-certificates is listed explicitly: with --no-install-recommends it no longer
# arrives as a recommend of curl, and TLS for curl/pip must not depend on that.
# HTTPS avoids proxy connection resets while fetching signed repository metadata.
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        sed -i -e 's|http://deb.debian.org|https://mirrors.aliyun.com|g' \
               -e 's|https://deb.debian.org|https://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
        && export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple; \
    else \
        sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get -o Acquire::Retries=3 update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "uv==${UV_VERSION}"

# Copy the workspace lock and member metadata before source code so dependency
# installation stays cacheable while matching the versions tested in CI.
COPY pyproject.toml uv.lock ./
COPY hindsight-all/pyproject.toml ./hindsight-all/
COPY hindsight-api/pyproject.toml ./hindsight-api/
COPY hindsight-api-slim/pyproject.toml ./api/
COPY hindsight-api-slim/README.md ./api/
COPY hindsight-all-slim/pyproject.toml ./hindsight-all-slim/
COPY hindsight-dev/pyproject.toml ./hindsight-dev/
COPY hindsight-clients/python/pyproject.toml ./hindsight-clients/python/
COPY hindsight-embed/pyproject.toml ./hindsight-embed/
RUN ln -s api hindsight-api-slim
# uv locks registry and artifact URLs. Use equivalent mirror URLs in this
# build's copy only, retaining every pinned version and artifact SHA256.
# Keep the explicit PyTorch CPU index identity; only mirror its wheel URLs.
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        sed -i -e 's|https://pypi.org/simple|https://mirrors.aliyun.com/pypi/simple|g' \
               -e 's|https://files.pythonhosted.org/packages/|https://mirrors.aliyun.com/pypi/packages/|g' \
               -e 's|https://download-r2.pytorch.org/whl/|https://mirrors.aliyun.com/pytorch-wheels/|g' \
               -e 's|https://download.pytorch.org/whl/cpu/|https://mirrors.aliyun.com/pytorch-wheels/cpu/|g' uv.lock; \
    fi

# Sync dependencies using appropriate extras based on INCLUDE_LOCAL_MODELS
# local-ml: torch, sentence-transformers, transformers, einops, flashrank (mlx is macOS arm64 only)
# embedded-db: pg0-embedded (always included for embedded PostgreSQL support)
# ONNX Runtime embeddings are intentionally not bundled into the official
# standalone image; install the local-onnx extra in custom images when needed.
ENV UV_PROJECT_ENVIRONMENT=/app/api/.venv
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        export UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple; \
    fi; \
    if [ "$INCLUDE_LOCAL_MODELS" = "true" ]; then \
        uv sync --locked --package hindsight-api-slim --no-install-package hindsight-api-slim --extra local-ml --extra embedded-db; \
    else \
        uv sync --locked --package hindsight-api-slim --no-install-package hindsight-api-slim --extra embedded-db; \
    fi

# Copy source code (alembic migrations are inside hindsight_api/)
WORKDIR /app/api
COPY hindsight-api-slim/hindsight_api ./hindsight_api

# Install the local package from the same validated lock after source is present.
WORKDIR /app
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        export UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple; \
    fi; \
    if [ "$INCLUDE_LOCAL_MODELS" = "true" ]; then \
        uv sync --locked --package hindsight-api-slim --extra local-ml --extra embedded-db; \
    else \
        uv sync --locked --package hindsight-api-slim --extra embedded-db; \
    fi \
    && uv pip check --python /app/api/.venv/bin/python

# =============================================================================
# Stage: SDK Builder (needed for Control Plane)
# =============================================================================
FROM crpi-evd17fzjlmaay0pd.cn-beijing.personal.cr.aliyuncs.com/lumos_diary/hindsight:node-24-slim AS sdk-builder

ARG USE_CN_MIRRORS

WORKDIR /app

# Copy root package files for npm workspaces
COPY package.json package-lock.json ./
COPY hindsight-clients/typescript/ ./hindsight-clients/typescript/

# Install and build SDK using workspace (--ignore-scripts skips git hooks setup)
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        export NPM_CONFIG_REGISTRY=https://registry.npmmirror.com NPM_CONFIG_REPLACE_REGISTRY_HOST=npmjs; \
    fi; \
    npm ci --ignore-scripts -w @vectorize-io/hindsight-client \
    && npm run build -w @vectorize-io/hindsight-client

# =============================================================================
# Stage: Control Plane Builder
# =============================================================================
FROM crpi-evd17fzjlmaay0pd.cn-beijing.personal.cr.aliyuncs.com/lumos_diary/hindsight:node-24-slim AS cp-builder

ARG USE_CN_MIRRORS

# Install from the original monorepo lock instead of resolving fresh versions.
# Preserve the workspace layout so Next.js can trace the local SDK and native packages.
WORKDIR /app/memory-poc
COPY package.json package-lock.json ./
COPY hindsight-control-plane/package.json ./hindsight-control-plane/
COPY hindsight-clients/typescript/package.json ./hindsight-clients/typescript/
COPY hindsight-docs/package.json ./hindsight-docs/
COPY hindsight-all-npm/package.json ./hindsight-all-npm/
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        export NPM_CONFIG_REGISTRY=https://registry.npmmirror.com NPM_CONFIG_REPLACE_REGISTRY_HOST=npmjs; \
    fi; \
    npm ci --ignore-scripts --include=optional -w @vectorize-io/hindsight-control-plane -w @vectorize-io/hindsight-client \
    && npm ls next -w @vectorize-io/hindsight-control-plane \
    && node -e 'require("lightningcss"); require("@tailwindcss/oxide")'

COPY hindsight-control-plane/ ./hindsight-control-plane/
COPY --from=sdk-builder /app/hindsight-clients/typescript/dist ./hindsight-clients/typescript/dist
WORKDIR /app/memory-poc/hindsight-control-plane

# Accept base path as build argument for reverse proxy deployments
# Usage: docker build --build-arg NEXT_PUBLIC_BASE_PATH=/hindsight ...
ARG NEXT_PUBLIC_BASE_PATH=""

# Build Control Plane - run next build first, then custom standalone copy
# (The build:standalone script expects a specific path structure that differs in Docker)
RUN npm exec -- next build

# Preserve the traced workspace tree (including nested node_modules and symlinks).
# The runtime still starts /app/control-plane/server.js; a small launcher delegates
# to the actual Next standalone server when it lives in a nested workspace.
RUN STANDALONE_ROOT=$(dirname "$(find .next/standalone -path '*/node_modules' -prune -o -name 'server.js' -print -quit)") && \
    test -f "$STANDALONE_ROOT/server.js" && \
    mkdir -p standalone && \
    cp -a .next/standalone/. standalone/ && \
    RELATIVE_ROOT=${STANDALONE_ROOT#".next/standalone"} && \
    TARGET="standalone${RELATIVE_ROOT}" && \
    mkdir -p "$TARGET/.next" "$TARGET/public" && \
    cp -r .next/static "$TARGET/.next/" && \
    cp -r public/. "$TARGET/public/" && \
    if [ -n "$RELATIVE_ROOT" ]; then \
      printf 'require(".%s/server.js");\n' "$RELATIVE_ROOT" > standalone/server.js; \
    fi && \
    test -f standalone/server.js && test -f "$TARGET/.next/BUILD_ID"

# =============================================================================
# Stage: Final Image - API Only
# =============================================================================
FROM crpi-evd17fzjlmaay0pd.cn-beijing.personal.cr.aliyuncs.com/lumos_diary/hindsight:python-3.11-slim AS api-only

ARG UV_VERSION
ARG USE_CN_MIRRORS

WORKDIR /app

# Note: libicu version varies by Debian version - try common versions in order
# Runtime images use uv directly; remove pip build tooling after installation so
# vulnerable setuptools-vendored packages and wheel are not shipped in production.
# `upgrade` before `install`: without it the image ships whatever package
# snapshot the base image was cut with, so security updates published since
# never reach the runtime layers - that is how 0.9.2 shipped openssl 3.5.6 with
# 3.5.7 available (#3906). The tradeoff is deliberate: two builds of the same
# commit can now resolve different package versions.
# HTTPS avoids proxy connection resets while fetching signed repository metadata.
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        sed -i -e 's|http://deb.debian.org|https://mirrors.aliyun.com|g' \
               -e 's|https://deb.debian.org|https://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
        && export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple; \
    else \
        sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get -o Acquire::Retries=3 update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    procps \
    libssl3 \
    libgssapi-krb5-2 \
    libossp-uuid16 \
    && (apt-get install -y --no-install-recommends libicu72 2>/dev/null || apt-get install -y --no-install-recommends libicu74 2>/dev/null || apt-get install -y --no-install-recommends libicu76 2>/dev/null || true) \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "uv==${UV_VERSION}" \
    && pip uninstall --yes setuptools wheel

RUN useradd -m -s /bin/bash hindsight

# Copy API with virtual environment from builder
COPY --chown=hindsight:hindsight --from=api-builder /app/api /app/api

# Copy startup script
COPY --chown=hindsight:hindsight docker/standalone/start-all.sh /app/start-all.sh
RUN chmod +x /app/start-all.sh

USER hindsight

# Create pg0 data directory as hindsight user so that Docker seeds new named
# volumes with correct ownership (UID 1000) on first use, avoiding the
# "Permission denied" error when mounting a fresh root-owned volume.
# Make /home/hindsight traversable when running with --user UID:GID overrides
# (default 0700 blocks traversal by non-owner UIDs needed for bind-mount ownership matching)
RUN mkdir -p /home/hindsight/.pg0 && chmod 755 /home/hindsight

ENV PATH="/app/api/.venv/bin:${PATH}"

# No tokenizer pre-download step: toktok compiles its vocabularies into the wheel,
# so token counting works offline with nothing cached at build time.

# Pre-download ML models to avoid runtime download (conditional)
# Only runs if both PRELOAD_ML_MODELS=true AND INCLUDE_LOCAL_MODELS=true
# Includes retry logic with exponential backoff for transient network failures
ARG PRELOAD_ML_MODELS
ARG INCLUDE_LOCAL_MODELS
ENV HF_HUB_DOWNLOAD_TIMEOUT=600
RUN if [ "$PRELOAD_ML_MODELS" = "true" ] && [ "$INCLUDE_LOCAL_MODELS" = "true" ]; then \
    MAX_RETRIES=3; \
    RETRY_DELAY=10; \
    for i in $(seq 1 "$MAX_RETRIES"); do \
      echo "Attempt $i/$MAX_RETRIES: Downloading ML models..."; \
      /app/api/.venv/bin/python -c "\
import os; os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '600'; \
from sentence_transformers import SentenceTransformer, CrossEncoder; \
print('Downloading embedding model...'); \
SentenceTransformer('BAAI/bge-small-en-v1.5'); \
print('Downloading cross-encoder model...'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2'); \
print('Models cached successfully')" && break; \
      if [ "$i" -lt "$MAX_RETRIES" ]; then \
        echo "Attempt $i failed, retrying in ${RETRY_DELAY}s..."; \
        sleep "$RETRY_DELAY"; \
        RETRY_DELAY=$((RETRY_DELAY * 2)); \
      fi; \
    done; \
    if [ "$i" -eq "$MAX_RETRIES" ] && ! /app/api/.venv/bin/python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')" 2>/dev/null; then \
      echo "ERROR: Failed to download models after $MAX_RETRIES attempts"; \
      exit 1; \
    fi; \
    elif [ "$INCLUDE_LOCAL_MODELS" != "true" ]; then echo "Skipping ML model preload (local-models not included)"; \
    else echo "Skipping ML model preload"; fi

EXPOSE 8888

ENV HINDSIGHT_API_HOST=0.0.0.0
ENV HINDSIGHT_API_PORT=8888
ENV HINDSIGHT_API_LOG_LEVEL=info
ENV HINDSIGHT_ENABLE_API=true
ENV HINDSIGHT_ENABLE_CP=false
ENV PYTHONUNBUFFERED=1
# Suppress verbose transformers/HuggingFace model loading warnings
ENV TRANSFORMERS_VERBOSITY=error
ENV HF_HUB_VERBOSITY=error
ENV TOKENIZERS_PARALLELISM=false

CMD ["/app/start-all.sh"]

# =============================================================================
# Stage: Final Image - Control Plane Only
# =============================================================================
FROM node:24-alpine AS cp-only

ARG USE_CN_MIRRORS

WORKDIR /app

# Copy built SDK
COPY --from=sdk-builder /app/hindsight-clients/typescript /app/sdk

# Copy Control Plane standalone build
WORKDIR /app/control-plane
COPY --from=cp-builder /app/memory-poc/hindsight-control-plane/standalone ./

WORKDIR /app

# Copy startup script
COPY docker/standalone/start-all.sh /app/start-all.sh
RUN chmod +x /app/start-all.sh

# Install bash for the shared startup script. No curl: this image performs no
# health check. start-all.sh probes only the API (gated on ENABLE_API, which
# this stage sets to false) and the LLM under the opt-in HINDSIGHT_WAIT_FOR_DEPS,
# which a control-plane-only container has no reason to set; the control-plane
# branch launches `node server.js` and waits on nothing. There is no HEALTHCHECK
# instruction either. `apk upgrade` runs first for the same reason the Debian
# stages run `apt-get upgrade` - see the comment on the api-only stage.
# npm is removed for the same reason the Debian stages remove pip's build
# tooling: nothing invokes it at runtime - start-all.sh launches the pre-built
# Next standalone bundle with `node server.js` - and dropping it leaves no
# scannable vulnerable tar component in the stage. corepack is deliberately
# kept: it has no node_modules tree and ships no tar package metadata, so a
# scanner reports nothing for it. The node base image unpacks npm from its own
# tarball rather than installing an apk package, so it has to go by path.
# The `[ -e ]` guard is deliberate: a bare `rm -rf` on a path a future base
# image no longer uses succeeds silently and npm quietly ships again. Fail the
# build instead, so the path assumption has to be revisited on a base bump.
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        sed -i -e 's|http://dl-cdn.alpinelinux.org/alpine|https://mirrors.aliyun.com/alpine|g' \
               -e 's|https://dl-cdn.alpinelinux.org/alpine|https://mirrors.aliyun.com/alpine|g' /etc/apk/repositories; \
    fi \
    && apk upgrade --no-cache && apk add --no-cache bash \
    && [ -e /usr/local/lib/node_modules/npm ] \
    && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx \
    && ! command -v npm

EXPOSE 9999

ENV NODE_ENV=production
ENV HINDSIGHT_CP_DATAPLANE_API_URL=http://localhost:8888
ENV HINDSIGHT_ENABLE_API=false
ENV HINDSIGHT_ENABLE_CP=true

CMD ["/app/start-all.sh"]

# =============================================================================
# Stage: Final Image - Standalone (both API and Control Plane)
# =============================================================================
FROM crpi-evd17fzjlmaay0pd.cn-beijing.personal.cr.aliyuncs.com/lumos_diary/hindsight:python-3.11-slim AS standalone

ARG UV_VERSION
ARG USE_CN_MIRRORS

WORKDIR /app

# Install uv and system dependencies. Node arrives separately, below.
# Note: libicu version varies by Debian version - try common versions in order
# Runtime images use uv directly; remove pip build tooling after installation so
# vulnerable setuptools-vendored packages and wheel are not shipped in production.
# `upgrade` before `install`: without it the image ships whatever package
# snapshot the base image was cut with, so security updates published since
# never reach the runtime layers - that is how 0.9.2 shipped openssl 3.5.6 with
# 3.5.7 available (#3906). The tradeoff is deliberate: two builds of the same
# commit can now resolve different package versions.
# HTTPS avoids proxy connection resets while fetching signed repository metadata.
RUN if [ "$USE_CN_MIRRORS" = "true" ]; then \
        sed -i -e 's|http://deb.debian.org|https://mirrors.aliyun.com|g' \
               -e 's|https://deb.debian.org|https://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
        && export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple; \
    else \
        sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get -o Acquire::Retries=3 update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    procps \
    libssl3 \
    libgssapi-krb5-2 \
    libossp-uuid16 \
    && (apt-get install -y --no-install-recommends libicu72 2>/dev/null || apt-get install -y --no-install-recommends libicu74 2>/dev/null || apt-get install -y --no-install-recommends libicu76 2>/dev/null || true) \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "uv==${UV_VERSION}" \
    && pip uninstall --yes setuptools wheel

# This is a Python base image, but it also runs the control plane - a pre-built
# Next standalone bundle launched with `node server.js` - so it needs a Node
# runtime. Take cp-builder's binary rather than NodeSource's apt repo. That
# bootstrap was a `curl | bash` from a third-party host at build time, it made
# builds non-reproducible (the remote script and repo move under a fixed
# Dockerfile), and it dragged ~14 packages into the runtime image that nothing
# runs: the whole GnuPG suite, used only to verify the repo key at build time,
# plus a second system Python (3.13, in a python:3.11 image).
#
# Copying the binary also means npm never arrives, so the previous removal by
# path - and its `[ -e ]` guard against a base bump moving that path - is gone
# with it. corepack does not come along either; nothing invoked it.
#
# node:24-slim and python:3.11-slim are both Debian and glibc is backward
# compatible, so the binary runs here. `node --version` fails the build if a
# base change on either side ever breaks that, rather than shipping an image
# whose control plane cannot start.
COPY --from=cp-builder /usr/local/bin/node /usr/local/bin/node
COPY --from=cp-builder /usr/local/LICENSE /usr/local/LICENSE
RUN node --version && ! command -v npm \
    && useradd -m -s /bin/bash hindsight

# Copy API with virtual environment from builder
COPY --chown=hindsight:hindsight --from=api-builder /app/api /app/api

# Copy built SDK
COPY --chown=hindsight:hindsight --from=sdk-builder /app/hindsight-clients/typescript /app/sdk

# Copy Control Plane standalone build
WORKDIR /app/control-plane
COPY --chown=hindsight:hindsight --from=cp-builder /app/memory-poc/hindsight-control-plane/standalone ./

WORKDIR /app

# Copy startup script
COPY --chown=hindsight:hindsight docker/standalone/start-all.sh /app/start-all.sh
RUN chmod +x /app/start-all.sh

USER hindsight

# Create pg0 data directory as hindsight user so that Docker seeds new named
# volumes with correct ownership (UID 1000) on first use, avoiding the
# "Permission denied" error when mounting a fresh root-owned volume.
# Make /home/hindsight traversable when running with --user UID:GID overrides
# (default 0700 blocks traversal by non-owner UIDs needed for bind-mount ownership matching)
RUN mkdir -p /home/hindsight/.pg0 && chmod 755 /home/hindsight

ENV PATH="/app/api/.venv/bin:${PATH}"

# No tokenizer pre-download step: toktok compiles its vocabularies into the wheel,
# so token counting works offline with nothing cached at build time.

# Pre-download ML models to avoid runtime download (conditional)
# Only runs if both PRELOAD_ML_MODELS=true AND INCLUDE_LOCAL_MODELS=true
# Includes retry logic with exponential backoff for transient network failures
ARG PRELOAD_ML_MODELS
ARG INCLUDE_LOCAL_MODELS
ENV HF_HUB_DOWNLOAD_TIMEOUT=600
RUN if [ "$PRELOAD_ML_MODELS" = "true" ] && [ "$INCLUDE_LOCAL_MODELS" = "true" ]; then \
    MAX_RETRIES=3; \
    RETRY_DELAY=10; \
    for i in $(seq 1 "$MAX_RETRIES"); do \
      echo "Attempt $i/$MAX_RETRIES: Downloading ML models..."; \
      /app/api/.venv/bin/python -c "\
import os; os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '600'; \
from sentence_transformers import SentenceTransformer, CrossEncoder; \
print('Downloading embedding model...'); \
SentenceTransformer('BAAI/bge-small-en-v1.5'); \
print('Downloading cross-encoder model...'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2'); \
print('Models cached successfully')" && break; \
      if [ "$i" -lt "$MAX_RETRIES" ]; then \
        echo "Attempt $i failed, retrying in ${RETRY_DELAY}s..."; \
        sleep "$RETRY_DELAY"; \
        RETRY_DELAY=$((RETRY_DELAY * 2)); \
      fi; \
    done; \
    if [ "$i" -eq "$MAX_RETRIES" ] && ! /app/api/.venv/bin/python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')" 2>/dev/null; then \
      echo "ERROR: Failed to download models after $MAX_RETRIES attempts"; \
      exit 1; \
    fi; \
    elif [ "$INCLUDE_LOCAL_MODELS" != "true" ]; then echo "Skipping ML model preload (local-models not included)"; \
    else echo "Skipping ML model preload"; fi

EXPOSE 8888 9999

ENV HINDSIGHT_API_HOST=0.0.0.0
ENV HINDSIGHT_API_PORT=8888
ENV HINDSIGHT_API_LOG_LEVEL=info
ENV NODE_ENV=production
ENV HINDSIGHT_CP_DATAPLANE_API_URL=http://localhost:8888
ENV HINDSIGHT_ENABLE_API=true
ENV HINDSIGHT_ENABLE_CP=true
ENV PYTHONUNBUFFERED=1
# Suppress verbose transformers/HuggingFace model loading warnings
ENV TRANSFORMERS_VERBOSITY=error
ENV HF_HUB_VERBOSITY=error
ENV TOKENIZERS_PARALLELISM=false

CMD ["/app/start-all.sh"]

# =============================================================================
# Stage aliases
# =============================================================================
FROM standalone AS default-both
FROM api-only AS default-api
FROM cp-only AS default-cp

# The last stage is what a build without --target produces.
# Use --target to pick another: docker build --target api-only .
FROM standalone
