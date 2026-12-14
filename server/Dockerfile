# Build from the repository root with the two Xian SDK contexts in Compose.

# WeChat voice messages are SILK v3; the channel transcodes them with this
# decoder and lame. Pinned to a reviewed commit.
FROM debian:trixie-slim AS silk
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential ca-certificates
RUN git clone https://github.com/kn007/silk-v3-decoder.git /src \
    && cd /src && git checkout 507be6bca8ce1fb977a061481f1d79e8c610e309 \
    && cd silk && make

FROM debian:trixie-slim AS fonts
RUN apt-get update && apt-get install -y --no-install-recommends fonts-arphic-gbsn00lp \
    && cp "$(find /usr/share/fonts -iname gbsn00lp.ttf -print -quit)" /post.ttf

FROM golang:1.27 AS builder
WORKDIR /src
COPY server/go.mod server/go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY server/ .
ARG RELEASE=dev
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/intentkit ./cmd/intentkit

FROM python:3.14-slim AS sdk
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential libpq-dev
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY --from=xian_py pyproject.toml README.md LICENSE /xian-py/
COPY --from=xian_py src /xian-py/src
COPY --from=xian_contracting packages/xian-accounts/pyproject.toml packages/xian-accounts/LICENSE packages/xian-accounts/README.md /xian-contracting/packages/xian-accounts/
COPY --from=xian_contracting packages/xian-accounts/src /xian-contracting/packages/xian-accounts/src
COPY --from=xian_contracting packages/xian-runtime-types/pyproject.toml packages/xian-runtime-types/LICENSE packages/xian-runtime-types/README.md /xian-contracting/packages/xian-runtime-types/
COPY --from=xian_contracting packages/xian-runtime-types/src /xian-contracting/packages/xian-runtime-types/src
COPY --from=xian_contracting packages/xian-compiler-core/pyproject.toml packages/xian-compiler-core/LICENSE packages/xian-compiler-core/README.md /xian-contracting/packages/xian-compiler-core/
COPY --from=xian_contracting packages/xian-compiler-core/src /xian-contracting/packages/xian-compiler-core/src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --group app --no-install-project
COPY intentkit/ ./intentkit/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --group app

FROM python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates lame wget libpq5 \
    && rm -rf /var/lib/apt/lists/* && useradd --no-create-home --uid 65532 nonroot
WORKDIR /app
COPY --from=sdk /app /app
COPY --from=sdk /xian-py /xian-py
COPY --from=sdk /xian-contracting /xian-contracting
COPY scripts/xian_bridge.py ./scripts/
COPY app/ ./app/
ENV PATH="/app/.venv/bin:$PATH" XIAN_BRIDGE=/app/scripts/xian_bridge.py
COPY --from=fonts /post.ttf /usr/local/share/fonts/post.ttf
COPY --from=fonts /usr/share/doc/fonts-arphic-gbsn00lp/copyright /usr/local/share/fonts/copyright
COPY --from=silk /src/silk/decoder /usr/local/bin/silk_v3_decoder
COPY --from=builder /out/intentkit /intentkit
ARG RELEASE=dev
ENV RELEASE=${RELEASE}
USER 65532:65532
EXPOSE 8000
ENTRYPOINT ["/intentkit"]
