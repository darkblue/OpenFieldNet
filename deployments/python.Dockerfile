FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
WORKDIR /app
ARG OFN_ZENOH=0
ARG OFN_REVIEW=0
RUN --mount=type=bind,source=.,target=/src,readonly --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then export SSL_CERT_FILE=/run/secrets/proxy_ca; fi && \
    cp /src/LICENSE /src/NOTICE /src/pyproject.toml /src/uv.lock /src/alembic.ini . && mkdir apps deployments && \
    cp -R /src/apps/center_api /src/apps/simulator apps/ && cp -R /src/packages . && \
    cp -R /src/deployments/migrations deployments/ && mkdir -p docs/benchmarks docs/results && cp -R /src/docs/benchmarks/phase-05 /src/docs/benchmarks/phase-07-4 docs/benchmarks/ && cp /src/docs/results/phase-51-gcs.json docs/results/ && \
    mkdir -p fixtures && cp -R /src/fixtures/flight-review fixtures/ && \
    mkdir -p configs/scenes && cp /src/configs/scenes/phase51-reference.json configs/scenes/ && \
    set --; if [ "$OFN_ZENOH" = 1 ]; then set -- "$@" --extra zenoh; fi; \
    if [ "$OFN_REVIEW" = 1 ]; then set -- "$@" --extra review; fi; \
    uv sync --locked --all-packages --no-dev --no-cache --no-editable "$@" && \
    mkdir -p /state/history && chmod 0700 /state/history && chown -R 10001:10001 /state && chmod -R a+rX /app
ENV PATH="/app/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
