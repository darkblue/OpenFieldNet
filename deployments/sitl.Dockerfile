FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391 AS px4
ARG PX4_BUILD_JOBS=2
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
        build-essential ca-certificates cmake git libssl-dev libxml2-utils ninja-build python3-venv \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /px4
RUN git clone --branch v1.16.0 https://github.com/PX4/PX4-Autopilot.git . \
    && test "$(git rev-parse HEAD)" = 6ea3539157ca358c70a515878b77077af7d4611d \
    && git submodule update --init --recursive \
    && python3 -m venv /opt/px4-build \
    && /opt/px4-build/bin/python -m pip install --no-cache-dir -r Tools/setup/requirements.txt \
    && PATH="/opt/px4-build/bin:$PATH" make -j"$PX4_BUILD_JOBS" px4_sitl_default \
    && strip build/px4_sitl_default/bin/px4

FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
RUN apt-get update -qq && apt-get install -y --no-install-recommends \
        ca-certificates libstdc++6 libssl3t64 python3 python3-venv \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN --mount=type=bind,source=.,target=/src,readonly --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    cp /src/pyproject.toml /src/uv.lock . && mkdir apps \
    && cp -R /src/apps/center_api /src/apps/simulator apps/ && cp -R /src/packages . \
    && uv sync --locked --package ofn-mavlink --no-dev --no-cache --no-editable \
    && .venv/bin/python -c "import ofn_mavlink.link"
COPY --from=px4 /px4/build/px4_sitl_default/bin /opt/px4/bin
COPY --from=px4 /px4/build/px4_sitl_default/etc /opt/px4/etc
COPY --from=px4 /px4/LICENSE /opt/px4/LICENSE
RUN mkdir -p /opt/px4/rootfs /state /state/log \
    && ln -s /state/log /opt/px4/rootfs/log \
    && chown -R 10001:10001 /opt/px4/rootfs /state
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "-m", "ofn_mavlink.link", "ingress", "--px4-build", "/opt/px4"]
