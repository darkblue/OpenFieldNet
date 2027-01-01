# Changelog

## 0.8.6 · Phase 8.6 candidate

- Add independent, read-only link evidence and bounded historical snapshots to Edge and Telemetry Observation.
- Report passive flight-controller heartbeat age and raw mode separately from serial health. Preserve the existing simulation-only control boundary.

## 0.8.5 · Phase 8.5

- Extend the existing bench with independent recorder inventory, physical evidence snapshots, and offline evidence ZIP verification.
- Preserve the newest validated simulation snapshot under center queue pressure. Report center arrival age, same-session sequence gaps, and the oldest history item awaiting application confirmation.
- Enforce the MQTT TLS 1.2 minimum and retain host verification, mTLS, and topic ACLs. Include native installation and evidence verification in candidate distribution checks.

## 0.8.4 — Remote ID observation

- Add an opt-in passive BLE monitor and standalone privacy-filtered aircraft location recorder.
- Extend verified archive and sampled diagnostics, and add Traffic Observation and a separate synthetic approach lab.

## 0.8.3 — History lifecycle and unattended recording

- Batch raw writes with independent wire and SQLite watermarks; add scheduled session rollover.
- Add local history protection, opt-in cleanup, sealed archives and authenticated center history.
- Add a Data Center workbench and a multi-recorder provisioning and boot evidence entry point.

## Phase 8.2 · 0.8.2

Add independent MAVLink journal, three-protocol diagnostics, authenticated sampled search and local multi-source review.

## Phase 8.1 · 0.8.1

Add optional passive CRSF receive and local journal, exact Linux host-rate readback, local history, recovery and native installation gates.

## Phase 8.0.1 · 0.8.0 GNSS integration candidate

Combine passive NMEA/UBX recording and historical review with Preview verification. Bind Edge and GNSS state separately. Check installed commands, PTY bytes, crash recovery and rollback on native runners. Physical serial, boot and power loss require separate evidence.

## 0.8.0 · Phase 7.8.3

Preview distribution adds dual-architecture validation, draft recovery and bilingual notes. No wheel, protocol, stable signing or on-device maintenance policy changes.


## Phase 8.0 · 0.8.0 candidate on top of #24

Added optional ofn-gnss passive service, UBX/NMEA wire capture, clock evidence, recoverable segments, offline GNSS Observation and board test reports. See [operator guide](docs/deployment/gnss-raspberry-pi.zh-CN.md).
## 0.8.0 · Phase 7.8.2

Stable per-user and instance deployments, approved normalization, user service mask handling, and offline Level 0–4 evidence review. See the [operator guide](docs/deployment/edge-install-quickstart.zh-CN.md).

## 0.7.9 · Phase 7.8.1

Single-architecture Pi kit, private runtime directory validation, receipt-less migration, explicit user services and separate setup, smoke and service evidence.

## 0.7.8 · Edge maintenance candidate

- Added release staging, signed-catalogue verification, local update history, SQLite backup, isolated health and one-shot rollback, and local device planning. Fixed legacy journal recognition and machine-readable installer output. No schema migration or unattended upgrade.

## 0.7.7 · Edge candidate

- Aligned the four edge distributions, added schema 3 build manifests, independent installation receipts, versioned native artifacts, build comparison and read-only device inventory. Preserved old report readers.

## Phase 7.7

- Separated historical station recovery checks from the live receipt page so new observations cannot displace the outage evidence.
- Fixed an Nginx redirect loop that hid the recording catalogue and prevented selecting clips for historical video alignment.
- Scheduled recorder samples by monotonic deadline. Retained immutable volumes, missed slots, clock evidence and capture diagnostics.
- Added Ground Test Monitor, browser-only OSD, independent desktop media input and a hardware evidence manifest.
- Connected series playback, raw sample statistics, scoped exports and segmented media sidecars to Flight Review.
- Packaged the bench instructions and added native recorder and browser regression checks.

## Phase 7.6

- Added a private Linux recorder with interrupted-session checks, sealed originals and offline verification in both native candidate bundles.
- Added GGA, RMC, GSA, GSV and GST history conversion, deterministic source identity, clock evidence, bounded volumes and independent historical flight topics.
- Extended Ground Review with per-source distributions, clock diagnostics, duplicate warnings and volume selection. Added provenance and clock records to selected exports. Fixed export serialization of boot UUIDs and clock timestamps.
- Preserved the v1 reader and independent media path. The [validation report](docs/reviews/phase-07-6-review.md) distinguishes cloud evidence from pending physical and GUI tests.

## Phase 7.5 ground mobility extension

Added historical GroundRun imports, immutable SQLite sessions, GGA and LAN report conversion, optional plan reference files, segmented MapLibre review, per-session statistics and bounded geographical and diagnostic exports. Added two synthetic recordings, cloud benchmarks and a three-node field runbook. The live device and operation interfaces are unchanged.

## Phase 7.5

Phase 7.5 adds a three-role integrated bench, native offline bundle tooling, immutable communication evidence import, offline review, and machine-readable MQTT workload gates.

## 0.1 development · simulation operations

Added target-scoped operator sessions, a virtual patrol console, four synthetic fault drills and durable request/receipt audit. Automatic safe holds survive reconnects. Database migration 0002 is additive.

## 0.1 development · first working slice

Added six synthetic MQTT identities, independent station journals, durable cloud telemetry, authenticated live map, status aging, cloud development configuration and acceptance tests.

## 0.1 development · distributed research workspace

Independent robot containers, typed transport adapters, seeded packet impairment and a separate scenario controller. Added station evidence, passive navigation risk events, a synthetic video fixture and terrain profiles, with research tabs in the dashboard. Included measured MQTT ingestion workloads at 1, 10, 50 and 100 nodes.

## 0.1 development · reproducible experiment evaluation

Added a seedable Python simulation world, label-blind navigation scoring, packet identity metrics, twelve standard scenarios and the Experiment Lab archive. Added live receipt-rate windows, video landmarks and synthetic route comparisons with axis-aligned restrictions and obstacle evidence.

## 0.1 development · batched telemetry ingestion

Batch center telemetry and station evidence writes, preserve receipt priority, and record burst tests and receive-to-commit latency for 100 simulated MQTT publishers.

## 0.1 development · PX4 SIH and MAVLink

Added an opt-in CPU-only PX4 SIH deployment, MQTT 5 binary telemetry, authenticated sampling and archive playback, and a send-only GCS gateway. Migration 0006 creates a dedicated frame archive. Added loopback transport experiments for UDP, TCP and two MQTT payload formats.

## 0.1 development · heterogeneous transport and independent video

Added Zenoh mTLS lab transport, UDP/TCP loopback references, marked replay frames and recorded transport comparisons. Added a separate MediaMTX profile with authenticated browser WHEP and internal RTSP.

## 0.1 development · multi-GCS integration and offline flight review

Added an independent passive ArduCopter SITL profile alongside PX4, a backend selector, and two fixed plus one mobile station with local receipt journals. Migrations 0007 and 0008 separate source archives and preserve station receipt provenance. Added optional ULog, DataFlash and TLog analysis, explicit clock anchors, synthetic coordinate registration, browser replay and an evidence-based GCS compatibility matrix.

## 0.1 development · dynamic SITL station membership

Added certificate-scoped enrollment, separate observation and backhaul sessions, MQTT wills, lease-based status, bounded local journals and durable topology history. Added a host lab CLI, browser topology and optional Zenoh Liveliness verification.

## 0.1 development · standalone Linux edge

Added an independent edge wheel, robot and station images, a shared WAL for local observations and station receipts, authenticated diagnostics, read-only Linux discovery, mocked inputs and an optional MQTT history archive. A user installer validates wheel digests and configuration before activation.

## 0.1 development · hardware readiness and runtime reliability

Added isolated edge diagnostics, reasoned SQLite loss and retention counters, readonly GGA and V4L2 observations, and versioned offline bundle verification. Existing station identity and historical acknowledgments are preserved. Added staged Pi preflight and bench reports, plus an isolated PostgreSQL durability trial.

## 0.1 development · Physical Raspberry Pi bench preparation

Phase 7.2 adds separate bench acceptance dimensions, completed-run SQLite and process evidence, report review, candidate build receipts and a Chinese Raspberry Pi quickstart. The Python distribution remains 0.1.0. Diagnostic probes now distinguish pending timeout, stale evidence and shutdown failure.

## 0.1 development · Simulation input and unified flight review

Add a browser-local Controller Inspector, an explicitly granted virtual-clock step and input archive, and a read-only multi-source Flight Review workbench. Existing native log parsers provide bounded replay series and explicit clock anchors. Archived WebM and MP4 recordings use authenticated HTTP file playback.

Extend controller diagnostics with standard and generic mappings, multiple device enumeration, connection-scoped stick calibration, deadzones, analog button evidence, and per-connection input curves in Flight Review. Document the Xbox 1708 USB and Bluetooth acceptance matrix.

## 0.1 development · Multi-path observability and command consistency

Add an isolated SQLite counter lab, per-path and per-session synthetic observations, time-bound coverage point evidence, separate latency and deadline workloads, and read-only unified replay tracks. Add mTLS MQTT and Zenoh synthetic LAN tools and a Raspberry Pi bench guide.
