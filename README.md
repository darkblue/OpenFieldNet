# OpenFieldNet

A cloud-first observability and simulation platform for civilian survey robotics. Follow three simulated aircraft, two fixed stations and one mobile station on an offline, synthetic MapLibre map. All six publish live MQTT 5 telemetry under separate certificate identities. The first slice is read-only.

[中文说明](README.zh-CN.md) · [Architecture](docs/architecture/overview.md) · [Protocol](docs/protocol/v1.md) · [Verification](docs/verification.md)

## Run the demo

Use the supplied Dev Container or a Linux cloud workspace with Python 3.12, uv, Node 22.12+ or 24, Make, OpenSSL and Docker Compose v2.

```sh
make demo
make viewer
```

Open the private HTTP preview for port 3000. Sign in with the generated viewer token. On platforms requiring a wildcard listener behind an authenticated HTTPS proxy, set `OFN_BIND=0.0.0.0 OFN_SECURE_COOKIE=1` for the demo. The default host binding is loopback. Broker and database ports stay inside Compose.

`make bootstrap` installs locked development dependencies. `make dev` starts the stack and Vite with hot reload. `make test`, `make lint` and `make build` exercise the Python tests, language checks and OCI builds. For `make e2e`, install Playwright Chromium from apps/dashboard or point CHROMIUM_PATH to a compatible existing browser. Stop the stack with `docker compose down`; named volumes preserve database and simulator sessions.

## Development scope

The protocol, transport, simulator and center are independent Python workspace members with src layouts. Station journals continue recording replaceable self-position samples during center outages. The dashboard distinguishes connection state from sample age and exposes location uncertainty. The synthetic contour artwork supplies map context; terrain assessment, navigation integrity, video and a simulation console belong to later stages.

The project follows [AGENTS.md](AGENTS.md) and the [research brief](CODEX_PROMPT.md). Project code is available under [Apache-2.0](LICENSE). Dependency licenses and deployment limits are recorded in [the compatibility ADR](docs/adr/0002-compatibility.md).
