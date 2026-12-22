# OpenFieldNet

[Remote ID 台架部署与历史观测](docs/deployment/remoteid-raspberry-pi.zh-CN.md) · [Phase 8.4 验收](docs/reviews/phase-08-4-review.md)

Phase 8.2 adds a passive MAVLink recorder and shared telemetry observation pages. [Architecture](docs/architecture/telemetry-observation.md) · [Raspberry Pi bench](docs/deployment/multi-protocol-bench.zh-CN.md)

Phase 8.1 adds optional passive CRSF recording and local history. [Architecture](docs/architecture/crsf-acquisition.md) · [Raspberry Pi guide](docs/deployment/crsf-raspberry-pi.zh-CN.md).

**Phase 8.0.1** integrates the passive GNSS recorder with verified Preview packaging. Version 0.8.0 alone does not identify GNSS builds. Check the [feature manifest](docs/architecture/version-management.md) and [deployment guide](docs/deployment/gnss-raspberry-pi.zh-CN.md). Preview.1 predates integration.

## Download OpenFieldNet Edge

[All releases and previews](https://github.com/darkblue/OpenFieldNet/releases) · [Preview downloads](https://github.com/darkblue/OpenFieldNet/releases?q=preview) · [Latest stable, when available](https://github.com/darkblue/OpenFieldNet/releases/latest)

Choose one **ofn-install** ZIP. [Raspberry Pi ARM64](docs/deployment/release-download.zh-CN.md#arm64) · [Linux AMD64](docs/deployment/release-download.zh-CN.md#amd64) · [Source archives](docs/deployment/release-download.zh-CN.md#source) · [History and rollback](docs/deployment/edge-update-recovery.zh-CN.md)

Previews are unsigned test builds. Check the architecture and independent digest before installation. A missing Latest link means no stable release is available. [Temporary CI builds](https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml) · [Publisher guide](docs/deployment/automated-release.zh-CN.md)
## Phase 8.0 · Passive GNSS

Optional Linux recorder and offline GNSS Observation. [树莓派安装](docs/deployment/gnss-raspberry-pi.zh-CN.md) · [自测](docs/deployment/gnss-selftest.zh-CN.md) · [审计](docs/reviews/phase-08-review.md)

## Edge 0.8.0 · Phase 7.8.2

[Install](docs/deployment/edge-install-quickstart.zh-CN.md) · [Normalize historical installations](docs/deployment/edge-legacy-migration.zh-CN.md) · [Review](docs/reviews/phase-07-8-2-review.md)

## Edge 0.7.9 · Phase 7.8.1

[Single-architecture installer](docs/deployment/edge-install-quickstart.zh-CN.md) · [Maintenance report](docs/reviews/phase-07-8-1-review.md)

## Edge 0.7.8 history

[Release channels](docs/deployment/edge-release-management.zh-CN.md) · [Local update CLI](docs/deployment/edge-update-client.zh-CN.md) · [Report](docs/reviews/phase-07-8-review.md). Upgrades require local authorization. Board acceptance remains NOT_RUN.

## Edge release 0.7.7

See [version management](docs/architecture/version-management.md) and the [upgrade and rollback guide](docs/deployment/edge-upgrade-rollback.zh-CN.md). Check ofn-edge --build-info locally and use the running service inventory separately.

## Phase 7.7 · Ground Test Monitor

Use make demo followed by make review in an isolated development checkout. Open Ground Test Monitor to inspect progressing local recordings and independent WebRTC, toggle Viewer OSD and review submitted evidence. Choose Series in Flight Review for cross-part playback and scoped exports. Hardware checks remain separate from cloud results.

[Candidate and results](docs/reviews/phase-07-7-review.md) · [Three-Pi acceptance](docs/deployment/phase-07-7-hardware-acceptance.zh-CN.md) · [Desktop camera](docs/deployment/phase-07-7-camera.zh-CN.md)

## Phase 7.6 · Read-only evidence and historical time

Record a private Linux experiment, seal its original files, convert NMEA or JSONL into bounded volumes and inspect independent flight-log topics in Flight Review → Ground Test Review. Clock Quality exposes uncertainty and missing evidence. No input is dispatched to live equipment.

[Recorder and three-Pi runbook](docs/deployment/phase-07-6-data-recorder.zh-CN.md) · [Clock experiments](docs/deployment/time-reference-bench.zh-CN.md) · [Architecture](docs/architecture/extended-history-archive.md) · [Validation and native packages](docs/reviews/phase-07-6-review.md)

## Phase 7.5 · Ground Test Review

In an isolated development workspace run `make demo`, then `make review`. Sign in using the operator credential from `make operator`. Open Flight Review → Ground Test Review → 载入两组合成轨迹. Select an event or map point, compare the two sessions, then download the evidence ZIP. All ground data stays in offline Review.

[Ground trial runbook](docs/deployment/phase-07-5-ground-mobility-test.zh-CN.md) · [Export guide](docs/deployment/history-export.zh-CN.md) · [Results and limits](docs/reviews/phase-07-5-ground-review.md)

## Phase 7.5

Phase 7.5 adds three-Pi bench roles, an authenticated evidence archive, and separate CI workload gates. See the [Chinese integrated bench runbook](docs/deployment/phase-07-5-integrated-bench.zh-CN.md) and [evidence design](docs/architecture/physical-bench-evidence.md).

A cloud-first observability and simulation platform for civilian survey robotics. Follow three simulated aircraft, two fixed stations and one mobile station on an offline, synthetic MapLibre map. All six publish live MQTT 5 telemetry under separate certificate identities. Viewers observe all sources. Authorized operators can change a selected virtual patrol and run fault drills.

[中文说明](README.zh-CN.md) · [Architecture](docs/architecture/overview.md) · [Protocol](docs/protocol/v1.md) · [Verification](docs/verification.md)

## Run the demo

Use the supplied Dev Container or a Linux cloud workspace with Python 3.12, uv, Node 22.12+ or 24, Make, OpenSSL and Docker Compose v2.

```sh
make demo
make viewer
```

Open the private HTTP preview for port 3000. Sign in with the generated viewer token. Use `make operator` to obtain the separate simulation credential. The operator console supports start, pause, end, animation modes, link outages, synthetic position and clock faults. Inspect the audit trail for simulator confirmation. On platforms requiring a wildcard listener behind an authenticated HTTPS proxy, set `OFN_BIND=0.0.0.0 OFN_SECURE_COOKIE=1` for the demo. The default host binding is loopback. Broker and database ports stay inside Compose.

`make bootstrap` installs locked development dependencies. `make dev` starts the stack and Vite with hot reload. `make test`, `make lint` and `make build` exercise the Python tests, language checks and OCI builds. For `make e2e`, install Playwright Chromium from apps/dashboard or point CHROMIUM_PATH to a compatible existing browser. Stop the stack with `docker compose down`; named volumes preserve database and simulator sessions.

## Development scope

The protocol, transport, simulator and center are independent Python workspace members with src layouts. Station journals continue recording replaceable self-position samples during center outages. The dashboard distinguishes connection state from sample age and exposes location uncertainty. The synthetic contour artwork supplies map context; terrain assessment, passive navigation integrity detection and video belong to later stages.

The project follows [AGENTS.md](AGENTS.md) and the [research brief](CODEX_PROMPT.md). Project code is available under [Apache-2.0](LICENSE). Dependency licenses and deployment limits are recorded in [the compatibility ADR](docs/adr/0002-compatibility.md).

[Simulation API and safety semantics](docs/protocol/simulation.md) · [Operations ADR](docs/adr/0003-simulation-operations.md)

## Configure synthetic nodes

The default Compose stack starts one robot agent per aircraft and one process per station. Edit the matching JSON file in `configs/nodes/` to set the fixture location, telemetry rate or synthetic network profile. Clone the service definition with an independently provisioned certificate, ACL, config file and persistent volume when adding another identity. Resolve any pending legacy operations before upgrading an existing deployment. The old shared patrol volume stays available for reference, while the replacements use independent stores and a higher generation floor.

[Distributed runtime ADR](docs/adr/0004-distributed-simulation.md) · [Baseline audit](docs/reviews/phase-01-review.md)

## Research workspace

The Dashboard includes Network, Simulation Lab, Terrain and Event Replay. The lab advances a deterministic experiment separately from live telemetry. Run an offline experiment with `uv run --locked --all-packages python -m ofn_simulator.scenario configs/scenarios/intermittent-link.json --output /tmp/openfieldnet-scenario.json`.

[Phase 2 delivery and measured limits](docs/reviews/phase-02-progress.md)

## Phase 03 experiments

Simulation Lab runs portable seeded scenarios and archives outcomes. Compare runs and export JSON or CSV. The experiment detail shows the virtual clock, synthetic ground truth, reported positions, station evidence and measured virtual link statistics. Operations continues to use telemetry observations only.

[Implementation and reproduction](docs/reviews/phase-03-implementation.md) · [Known issues](KNOWN_ISSUES.md) · [Scenario fixtures](configs/scenarios/phase-03/README.md)

## Phase 04 · PX4 SIH and MAVLink

The optional SITL overlay runs pinned PX4 SIH, a dedicated TLS broker, binary telemetry capture and a send-only GCS gateway. The authenticated **MAVLink Inspector** presents live message statistics, normalized observations and a separate archive playback view.

```sh
make sitl
```

Open the private 3000 preview and log in as a viewer. The default Python demo remains available through `make demo`. Follow the architecture guide for POSIX prerequisites, where to attach a GCS on the isolated network, and how to export PX4 flight logs. [SITL architecture](docs/architecture/sitl.md) · [Measured protocol comparison](docs/reviews/phase-04-protocol-performance.md)

## Phase 05 · Heterogeneous telemetry and independent media

Run `make media` for the optional MediaMTX/FFmpeg profile. Sign in as a viewer and open **Live Video** in a browser with access to the configured ICE candidate. **Protocol Lab** displays archived real transport measurements. Default telemetry remains MQTT. Zenoh, native reference transports and measured software impairments run in the separate lab.

[Media deployment](docs/architecture/media.md) · [Transport and Zenoh lab](docs/architecture/transport.md) · [Measured results](docs/benchmarks/phase-05/README.md)

### Phase 5.1 · Multi-GCS and offline review

Run `make ardupilot` on AMD64 Linux to start the pinned ArduCopter simulator with three independent MQTT reception stations. The PX4 SIH profile remains available through `make sitl`. Choose the source in **MAVLink Inspector** and open **Station Observation** to inspect archived receptions. Use `make review` to enable flight-log import, bounded CSV and replay queries, explicit time alignment and the synthetic scene registry. Start MediaMTX separately through the existing media profile.

[Architecture and Compose instructions](docs/architecture/multi-sitl.md) · [Compatibility matrix](docs/deployment/mission-planner-acceptance.md) · [Integration evidence](docs/reviews/phase-51-review.md)

### Phase 5.2 · Dynamic station membership

After `make ardupilot`, use `python3 scripts/station_lab.py join station-lab-road --kind vehicle` to add an independent station while SITL is running. Open **Dynamic Topology** to view live state, last known positions and lifecycle history. The lab command also manages simulated interruptions and local cache inspection. [Development protocol and startup](docs/architecture/dynamic-stations.md)

### Phase 06 · standalone Linux edge

Run docker compose -f compose.edge.yaml up --build for an offline mock robot, or install the standalone ofn-edge wheel. The station image shares the edge journal and retains the existing MQTT membership path. [Linux installation and deployment](docs/deployment/edge-linux.md) · [Station profiles](docs/deployment/station-profiles.md)

Raspberry Pi 3B, 4B and their interchangeable roles share the native ARM64 wheelhouse. [Reference profiles and long-run bench procedure](docs/deployment/raspberry-pi.md)

### Phase 7.1 edge installation and acceptance

The Raspberry Pi reference profiles, offline ARM64 bundle, and staged diagnostic tools are covered in the [reference deployment](docs/deployment/raspberry-pi.md), [Phase 7.1 results](docs/reviews/phase-07-1-review.md), and [Phase 7.2 bench plan](docs/deployment/phase-07-hardware-bench.md).

### Simulation input and flight review

Controller Inspector detects multiple local controllers, shows sticks and analog triggers for the browser's standard mapping, and displays numbered channels for other mappings. Explicit Python simulation steps can be reviewed as per-connection input curves in Flight Review. The first physical reference is the Xbox Wireless Controller Model 1708. [Windows acceptance guide](docs/deployment/xbox-1708-acceptance.zh-CN.md)

Flight Review includes a synchronized map, telemetry, event and video demo. Run make review to enable log and approved recording imports. [Flight Review guide](docs/deployment/flight-review.zh-CN.md) · [Evidence and limits](docs/reviews/phase-07-3-review.md)

### Phase 7.4 · Communication observability and transaction evidence

Run `make communication-lab` to generate a reproducible report from isolated synthetic sensor, counter and SQLite experiments. In the Dashboard, open **Command Consistency Lab**, **Communication Quality**, **Coverage Lab**, or **Latency & Deadline Lab**. Each scenario opens directly in **Flight Review**. [Architecture](docs/architecture/communication-observability.md) · [Experiment report](docs/reviews/phase-07-4-review.md) · [Raspberry Pi LAN bench guide](docs/deployment/phase-07-4-network-bench.zh-CN.md)

## Phase 8.3 history lifecycle

See the [history design](docs/architecture/history-lifecycle.md) and [Raspberry Pi operator guide](docs/deployment/edge-history-lifecycle.zh-CN.md) for passive recording, verified archives and opt-in retention.

[Testing, CI and release gates](docs/development-ci.zh-CN.md)

### Phase 8.5 hardware acceptance

Use `ofn-edge bench plan` for the read-only inventory and `ofn-edge bench verify --source evidence.zip` for the offline evidence check. The bench report keeps Linux-native and physical Raspberry Pi results separate. See the [Raspberry Pi acceptance checklist](docs/deployment/phase-08-5-hardware-acceptance.zh-CN.md).
