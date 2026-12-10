FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
WORKDIR /app
ARG EDGE_PACKAGE=ofn-edge
ARG EDGE_EXTRA=
RUN --mount=type=bind,source=.,target=/src,readonly --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    cp -R /src/pyproject.toml /src/uv.lock /src/apps /src/packages . && \
    set --; if [ -n "$EDGE_EXTRA" ]; then set -- --extra "$EDGE_EXTRA"; fi; \
    uv sync --package "$EDGE_PACKAGE" --locked --no-dev --no-cache --no-editable "$@"

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
COPY --from=build /app/.venv /app/.venv
COPY configs/edge/robot.toml /etc/openfieldnet/edge.toml
COPY LICENSE NOTICE /usr/share/doc/openfieldnet/
RUN mkdir -m 0700 /state && chown 10001:10001 /state && chmod -R a+rX /app /etc/openfieldnet && \
    sed -i 's@directory = "state/robot"@directory = "/state"@' /etc/openfieldnet/edge.toml
ENV PATH="/app/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["ofn-edge", "--config", "/etc/openfieldnet/edge.toml", "run"]
