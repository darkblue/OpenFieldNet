# OpenFieldNet

[Chinese README](README.zh-CN.md)

OpenFieldNet is an Apache-2.0, cloud-first observability and simulation platform for civilian mobile robotics. It combines MQTT 5 telemetry, independent station observations, historical review, and optional Linux Edge recorders. The default demo uses synthetic data and isolated simulated operations. Real-device adapters are read-only and disabled by default.

[Architecture](docs/architecture/overview.md) · [Telemetry protocol](docs/protocol/v1.md) · [Verification](docs/verification.md) · [Known issues](KNOWN_ISSUES.md) · [License](LICENSE)

## Current version and downloads

- **Development candidate** — Edge `0.8.6`, Phase 8.6, adds the read-only link health view. Phase 8.5 introduced hardware acceptance. Includes `ofn-edge bench plan` for read-only inventory and `ofn-edge bench verify --source evidence.zip` for offline evidence checks. Physical board, radio, power-loss, and endurance tests require separate evidence. [Phase 8.5 report](docs/reviews/phase-08-5-review.md) · [Raspberry Pi checklist (Chinese)](docs/deployment/phase-08-5-hardware-acceptance.zh-CN.md)
- **Latest public Preview** — [`v0.8.5-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.5-preview.1). [All releases](https://github.com/darkblue/OpenFieldNet/releases) · [Native CI builds](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml)

Choose one `ofn-install` ZIP for **Raspberry Pi ARM64** or **Linux AMD64** and verify its digest before installing. Public Previews are unsigned. [Download and verification guide (Chinese)](docs/deployment/release-download.zh-CN.md) · [Installation and migration (Chinese)](docs/deployment/edge-install-quickstart.zh-CN.md) · [Update recovery (Chinese)](docs/deployment/edge-update-recovery.zh-CN.md)

Earlier public Previews, newest first:

| Preview | Included milestone |
| --- | --- |
| [`v0.8.4-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.4-preview.1) | Remote ID observation |
| [`v0.8.3-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.3-preview.1) | History lifecycle and unattended recording |
| [`v0.8.0-preview.2`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.0-preview.2) | GNSS mainline integration |
| [`v0.8.0-preview.1`](https://github.com/darkblue/OpenFieldNet/releases/tag/v0.8.0-preview.1) | Standard Edge deployment, before GNSS integration |

For builds that share version `0.8.0`, check the build ID and feature manifest with `ofn-edge --build-info`. Check the running service identity separately. [Version management](docs/architecture/version-management.md)

## Run the demo

Use the supplied Dev Container or a Linux workspace with Python 3.12, uv, Node.js 22.12+ or 24, Make, OpenSSL, and Docker Compose v2.

```sh
make demo
make viewer
```

Open the private preview on port 3000 and sign in with the generated token. The default map shows three simulated aircraft, two fixed stations, and one mobile station. Use `make operator` for the separate credential for virtual patrols and simulated fault drills. The default listener binds to loopback. For private previews behind an authenticated HTTPS proxy that require a wildcard listener, run `OFN_BIND=0.0.0.0 OFN_SECURE_COOKIE=1 make demo`. The broker and database remain inside Compose.

| Command | Purpose |
| --- | --- |
| `make bootstrap` | Prepare local credentials and install locked development dependencies |
| `make dev` | Start the demo and the Vite development server |
| `make test`, `make lint`, `make build` | Run Python tests, check source code, and build the frontend and OCI images |
| `make e2e` | Run browser checks against the demo after installing Playwright Chromium under `apps/dashboard` |
| `docker compose down` | Stop the stack and preserve named volumes |

## Workspaces and deployment guides

| Entry point | What it enables |
| --- | --- |
| `make sitl` or `make ardupilot` | Optional PX4 SIH or ArduCopter and independent station observations. [SITL setup](docs/architecture/multi-sitl.md) · [Dynamic stations](docs/architecture/dynamic-stations.md) |
| `make review` | Flight Review, log imports, ground trajectory comparison, and bounded exports. [Flight Review guide (Chinese)](docs/deployment/flight-review.zh-CN.md) · [Export guide (Chinese)](docs/deployment/history-export.zh-CN.md) · [Ground mobility results](docs/reviews/phase-07-5-ground-review.md) |
| `make media` or `make media-srt` | Optional MediaMTX profiles with separate video transport. [Media architecture](docs/architecture/media.md) |
| `make communication-lab` | Reproducible synthetic network and transaction evidence. [Communication metrics](docs/architecture/communication-observability.md) |
| Standalone `ofn-edge` | Offline recording and separate Edge deployments. [Linux installation](docs/deployment/edge-linux.md) · [Raspberry Pi profiles](docs/deployment/raspberry-pi.md) · [Multi-protocol bench (Chinese)](docs/deployment/multi-protocol-bench.zh-CN.md) |

Node fixtures live in `configs/nodes/` and reproducible scenarios in `configs/scenarios/`. The Python workspace separates the protocol, transport, simulator, center, and Edge components. The React and MapLibre dashboard is in `apps/dashboard/`. [Contributor instructions](AGENTS.md) · [Testing and release gates (Chinese)](docs/development-ci.zh-CN.md)

## Development history

Phases are listed from newest to oldest. The Edge version column identifies a distinct version where applicable. The [Changelog](CHANGELOG.md) contains the detailed changes.

| Phase | Edge version | Scope and review |
| --- | --- | --- |
| 8.6 | 0.8.6 | [Read-only link health](docs/reviews/phase-08-6-review.md). Independent evidence for collectors, IP access, service reachability, and media. |
| 8.5 | 0.8.5 | [Hardware acceptance and telemetry reliability](docs/reviews/phase-08-5-review.md). Adds read-only recorder inventory, evidence ZIP verification, latest-snapshot handling under queue pressure, and TLS diagnostics. |
| 8.4 | 0.8.4 | [Remote ID observation](docs/reviews/phase-08-4-review.md). Adds opt-in passive BLE capture, privacy-filtered historical observations, and a separate synthetic traffic lab. |
| 8.3.1 | — | [Test and CI efficiency](docs/reviews/phase-08-3-1-ci-audit.md). Separates fast, integration, scheduled, and release validation while retaining native release gates. |
| 8.3 | 0.8.3 | [History lifecycle and unattended recording](docs/reviews/phase-08-3-review.md). Adds the Data Center, verified archives, batched writes, protected retention, and boot evidence. |
| 8.2 | 0.8.2 | [Unified telemetry observation](docs/reviews/phase-08-2-review.md). Adds independent MAVLink recording and shared diagnostics and historical review for GNSS, CRSF, and MAVLink. |
| 8.1 | 0.8.1 | [Passive CRSF observation](docs/reviews/phase-08-1-review.md). Adds optional receive-only recording, Linux baud-rate readback, local history, and recovery. |
| 8.0.1 | 0.8.0 | [GNSS mainline integration](docs/reviews/phase-08-0-1-review.md). Packages the passive GNSS recorder in verified native Preview installers. |
| 8.0 | 0.8.0 | [Passive GNSS acquisition](docs/reviews/phase-08-review.md). Adds NMEA and UBX capture, clock evidence, recoverable segments, and offline GNSS review. |
| 7.8.3 | 0.8.0 | [Verified Preview publishing](docs/reviews/phase-07-8-3-review.md). Adds dual-architecture release verification, draft recovery, and bilingual release notes. |
| 7.8.2 | 0.8.0 | [Standard Edge deployment](docs/reviews/phase-07-8-2-review.md). Standardizes per-user paths, service instances, legacy normalization, and bench evidence. |
| 7.8.1 | 0.7.9 | [Installer reliability](docs/reviews/phase-07-8-1-review.md). Adds single-architecture kits, state directory validation, and receipt-less migration. |
| 7.8 | 0.7.8 | [Edge release and maintenance](docs/reviews/phase-07-8-review.md). Adds local update workflows, health checks, backups, and rollback. |
| 7.7 | 0.7.7 | [Build identity and ground test monitoring](docs/reviews/phase-07-7-review.md). Adds versioned artifacts, build receipts, hardware acceptance, series playback, and viewer-side video overlays. |
| 7.6 | — | [Evidence recording and clock evidence](docs/reviews/phase-07-6-review.md). Adds sealed originals, bounded volumes, expanded GNSS and flight logs, and clock diagnostics. |
| 7.5 | — | [Integrated bench and ground mobility](docs/reviews/phase-07-5-review.md). Adds three-node bench evidence, trajectory comparison, and bounded exports. |
| 7.4 | — | [Communication observability and transaction evidence](docs/reviews/phase-07-4-review.md). Adds synthetic network, command consistency, coverage evidence, and latency labs. |
| 7.3 | — | [Simulation input and flight review](docs/reviews/phase-07-3-review.md). Adds Controller Inspector, Xbox 1708 acceptance procedures, and synchronized historical review. |
| 7.2 | — | [Raspberry Pi bench validation](docs/reviews/phase-07-2-review.md). Adds staged board evidence, endurance checks, and explicit hardware test status. |
| 7.1 | — | [Hardware readiness and reliability](docs/reviews/phase-07-1-review.md). Adds Raspberry Pi reference profiles, offline installation, and runtime diagnostics. |
| 6 | — | [Standalone Linux Edge](docs/reviews/phase-06-review.md). Adds standalone Robot and Station Edge runtimes with local SQLite, systemd deployment, and native ARM64 builds. |
| 5.2 | — | [Dynamic station membership](docs/reviews/phase-52-review.md). Adds independent station lifecycle, local backlog recovery, and topology history. |
| 5.1 | — | [Multi-GCS and offline review](docs/reviews/phase-51-review.md). Adds ArduCopter alongside PX4, independent reception evidence, flight-log review, and scene registration. |
| 5 | — | [Heterogeneous telemetry and media](docs/reviews/phase-05-review.md). Adds optional Zenoh experiments and separate MediaMTX video using WebRTC, RTSP, or SRT. |
| 4 | — | [PX4 SIH and MAVLink](docs/reviews/phase-04-sitl.md). Adds isolated software-in-the-loop telemetry, raw MAVLink transport, and a read-only GCS gateway. |
| 3 | — | [Reproducible experiments](docs/reviews/phase-03-implementation.md). Adds seeded scenarios, network and navigation-integrity diagnostics, and evidence export. |
| 2 | — | [Distributed simulation and research tools](docs/reviews/phase-02-progress.md). Adds independent simulated nodes, local journals, and research views. |
| 1 | — | [Cloud platform foundation](docs/reviews/phase-01-review.md). Adds the first end-to-end MQTT telemetry, center API, synthetic map, and isolated simulation console. |
