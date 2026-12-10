AGENTS.md — OpenFieldNet
Mission and scope
OpenFieldNet is an Apache-2.0 civilian mobile robotics observability and simulation platform. Initial focus: live telemetry, simulated operations, navigation integrity monitoring, ground-station observations, video review, and terrain safety assessment. Business media backfill is secondary. Cloud-first development and deployment; ARM Linux edge portability; future STM32/ESP32 protocol boundary. Python is the primary language; TypeScript is allowed for the web UI.
Non-negotiable safety boundaries
- Default to simulation and synthetic fixtures. Real-device adapters are read-only and disabled by default. Never implement or enable real actuator commands, arming, mission upload, autonomous rerouting, or modification of flight-controller safety parameters without a separately reviewed scope. Do not bypass geofences or independent safety protections.
- Treat GNSS/electromagnetic anomalies as uncertain evidence, not confirmed attacks. Implement passive integrity assessment, logging, operator warnings, and simulation of safe failure. Do not generate interference, build interference-evasion capabilities, or implement continued autonomous navigation in untrusted positioning conditions.
- Ground-station observations and video are evidence for review, not trusted replacement navigation. Preserve source, timing, calibration and uncertainty. Do not implement actual RF localization or automatic visual geolocation for navigation in this phase.
- Terrain and return-route features are simulation/advisory only, using synthetic DEM by default. Unknown terrain, invalid position, coordinate ambiguity or restricted areas must fail closed. Never auto-execute suggested routes. Real flight safety remains with independent validated flight-control systems and approved operational procedures.
- Separate simulated operation topics and identities from real telemetry. No stale command replay; no retained command requests. Include tests proving isolation.
Architecture and dependencies
- Follow modular monorepo with uv workspace, src layout, Python 3.12 proposed baseline, pyproject and lockfile. Use FastAPI/Pydantic, MQTT 5 with Paho/Mosquitto, PostgreSQL/PostGIS, SQLite, React/TypeScript/MapLibre. Zenoh behind a future transport interface. Confirm compatibility before pinning.
- Apps depend on shared packages, not vice versa. Protocol models are independent of storage, network and UI. Use typed Protocol interfaces for transport, clock, storage, device adapters and observation providers. Prefer dependency injection and deterministic tests.
- Keep telemetry, simulated operations, media and historical sync separated. Never route video bytes through telemetry topics. Do not block live state projection with historical uploads.
- Store events immutably where practical. Use globally unique IDs, source session and sequence, capture and receive timestamps, schema version, data quality. Persist unique constraints; do not rely on in-memory dedup alone. Distinguish latest state from historical events and connection from freshness.
- MQTT QoS is not business durability. Use explicit persistence confirmations where required. Bound queues, surface drops, use retention/expiry deliberately, and avoid silent loss of important events.
- Use UTC timestamps for storage, monotonic time for local durations, explicit units and CRS/vertical datum for geographic data. Preserve unknown values; never fabricate position, quality, freshness or measurements.
Development workflow
1. Inspect repository and nearest applicable AGENTS.md before editing; preserve user changes.
2. For cross-module changes, document a short plan, interfaces, risks and acceptance criteria. Record material decisions in docs/adr/.
3. Build working vertical slices rather than empty scaffolds. Keep commits focused; do not commit or push without authorization where applicable.
4. Run relevant tests, lint, type checks and build; report commands and actual outcomes, including skipped or failed checks.
5. Update README, schema docs, migrations, safety limitations and changelog when behavior changes.
6. Never silently change project scope, license, cloud provider or resource cost. Ask for approval when real hardware/control, safety boundaries, paid resources, production secrets or public releases are involved.
Code and quality
- Use type annotations, explicit error handling, structured logs, async cancellation/timeouts, bounded resources, small modules. Ruff formatting/lint and mypy; pytest/pytest-asyncio; Playwright for critical UI flows.
- Use reproducible fixtures with seeded randomness and controllable virtual time. No tests require actual aircraft, radio equipment, credentials or real geographic targets.
- Add tests for deduplication, out-of-order events, stale-state projection, disconnect/reconnect, process restart, queue pressure, invalid input, missing GNSS observations, video clock mismatch, DEM NoData, geofence violations, and simulation/hardware isolation.
- APIs must be versioned; backward-incompatible protocol changes require ADR and migration notes. Keep schema contracts and generated artifacts synchronized.
Cloud deployment and security
- Provide Docker Compose and Dev Container/Codespaces configuration. Build AMD64/ARM64 images where feasible; document untested platforms. Prefer reproducible version pins over latest tags.
- TLS, per-device credentials, least-privilege MQTT ACL, API authentication, audit logs and secret injection. No public database or unauthenticated broker. Do not log secrets or private raw media. Keep default demo isolated from production.
- No automatic purchase/provisioning, remote push, public release or deployment to a real environment without explicit authorization. Never include company production data or airport operational datasets in fixtures.
- Maintain dependency/license inventory; preserve third-party notices. Project code Apache-2.0 does not change third-party licenses.
Commands and definition of done
Expected entry points: make bootstrap, make dev, make demo, make test, make lint, make build. Provide health checks and documented cloud preview URL/port configuration, not a fabricated live URL. A task is complete only when its working implementation, tests, docs and limitations are present. Clearly label simulated outputs, assumptions, unsupported cases and real-world validation gaps.

## Incremental Development Rules

* Inspect and understand existing implementations before creating new modules.
* Do not rewrite working components without a documented technical reason.
* Do not create parallel implementations of existing functionality.
* Preserve backward compatibility unless an architectural decision explicitly requires a breaking change.
* Every development phase must leave the repository in a runnable state.
* Maintain architecture decision records for significant technical changes.

## Distributed Node Rules

* Each simulated device and station must have an independent identity and lifecycle.
* Nodes must communicate through explicit transport interfaces.
* Do not use shared memory or direct access to another node’s database as a substitute for network communication.
* Device state, raw telemetry events, and historical observations must remain logically separate.
* Historical events must not overwrite newer live state.

## Simulation Rules

* Simulation is a first-class component of OpenFieldNet.
* Use deterministic random seeds for reproducible experiments.
* Distinguish simulation time from wall-clock time.
* All fault injection must be isolated from real hardware interfaces.
* Never present synthetic results as measured real-world performance.
* Store experiment configurations, execution results, and environment metadata.

## Navigation Integrity Rules

* Treat position estimates as observations with uncertainty, provenance, and freshness.
* Do not assume that GNSS-derived coordinates are always correct.
* Distinguish missing data, degraded quality, inconsistent observations, and untrusted data.
* Do not automatically classify anomalies as deliberate interference or spoofing.
* Navigation integrity modules are monitoring and diagnostic components.
* Simulation and diagnostic outputs must not be connected directly to real-world flight actuation.

## Real-time Telemetry Rules

* Keep live telemetry separate from historical data synchronization.
* Preserve original observation timestamps.
* Explicitly identify stale, delayed, and unavailable data.
* Measure latency distributions rather than relying only on averages.
* Avoid unbounded queues and uncontrolled memory growth.
* Document all performance measurements and their limitations.

## Operation Safety Rules

* Operations implemented during the simulation phase must target simulated devices only.
* Reject expired or unauthorized operation requests.
* Record operation requests, state transitions, and results.
* Do not replay expired operations after network recovery.
* Maintain strict separation between simulation interfaces and real hardware control.

## Terrain and Video Rules

* Terrain elevation data must include source, resolution, datum, and quality metadata.
* Missing terrain information must not be interpreted as safe terrain.
* Digital elevation models are not complete obstacle databases.
* Video observations and position estimates must retain independent provenance.
* Route evaluation is simulation-only and must not automatically execute real-world movement.

## Testing and Reporting Rules

* Run existing tests before modifying major components.
* Add regression tests for every corrected defect.
* Test duplicate, delayed, reordered, missing, and stale data.
* Test process restart and persistence behavior.
* Benchmark actual implementations rather than estimating performance.
* Never fabricate test results or silently ignore failed tests.
* Clearly report unavailable test environments and unsupported features.

## Cloud Development Rules

* All development and simulation workflows must be cloud-compatible.
* Prefer reproducible containerized environments.
* Maintain AMD64 and ARM64 compatibility wherever practical.
* Do not create paid cloud infrastructure without explicit approval.
* Never commit credentials, private keys, or production secrets.
* Keep local embedded hardware adapters separate from cloud simulation services.

References
- https://eclipse.dev/paho/clients/python/docs/
- https://github.com/eclipse-zenoh/zenoh-python
- https://docs.px4.io/main/en/config/safety
- https://docs.px4.io/main/en/flying/geofence

## Transport Architecture Rules

- Keep all business logic independent of concrete transport implementations.
- MQTT remains the default transport until an evidence-based architectural decision changes it.
- Support alternative transport adapters without rewriting existing application modules.
- Preserve original MAVLink frame bytes when raw frame fidelity is required.
- Do not assume that different protocols provide identical delivery semantics.
- Explicitly document transport capabilities and limitations.

## Network Evaluation Rules

- Compare protocols using equivalent telemetry input and documented experimental conditions.
- Distinguish simulated inputs, measured results, derived metrics, and unavailable metrics.
- Never fabricate benchmark results.
- Report latency distributions, sample sizes, resource usage, and data freshness.
- Do not report accurate one-way latency without valid clock synchronization.
- Keep network experiments isolated from real-world device actuation.
- Do not interpret software network impairment tests as RF interference resistance.

## Data Consistency Rules

- Preserve original observation timestamps and data provenance.
- Distinguish original telemetry events from independent station observations.
- Deduplicate business records without deleting legitimate observation evidence.
- Historical telemetry must never overwrite newer live state.
- Keep live telemetry, historical replay, and persistent records separate.
- Never replay expired operations after connectivity recovery.

## Transport Security Rules

- Default to read-only telemetry interfaces.
- Authenticate devices, stations, and services.
- Apply least-privilege access policies.
- Do not expose unauthenticated MAVLink endpoints to the public Internet.
- Do not commit credentials or production secrets.
- Keep simulation networks isolated from real hardware interfaces.

## Resource Management Rules

- Keep heavyweight simulation components optional.
- Monitor container images, build caches, logs, and persistent storage.
- Preserve cloud development compatibility.
- Evaluate ARM64 compatibility before introducing new mandatory dependencies.
- Never claim hardware validation based solely on cross-compilation or emulation.
- Do not delete persistent data or experiment results during automated cleanup.

## Station Membership and Topology Rules

- Enroll simulated stations explicitly. Bind each permanent station identity to its exact transport rights. Separate enrollment, observation, backhaul and operation permissions.
- Keep the process incarnation, process session, connection generation and message sequence distinct. Fence delayed offline events against the currently accepted generations. Preserve lifecycle and receipt evidence across disconnects and deprovisioning.
- Treat Last Will and Liveliness as reachability evidence. If a station cannot report, mark its internal health, observations, storage and clock quality unknown. Label last known positions and the origin of each topology edge.
- Keep reachable observation paths operational during injected backhaul outages. Persist original time and station identity locally, then acknowledge after idempotent delivery. Use actual receipts as observation evidence.
- Keep lab lifecycle automation scoped to simulation nodes. The web API must not hold a container socket, CA signing keys or flight-control permissions.

## Edge Runtime Architecture Rules

* Cloud services and edge runtimes must remain independently deployable.
* Edge services must not require heavyweight simulation or development dependencies.
* Robot and station runtimes should share reusable core components.
* Hardware-specific functionality must be implemented through explicit provider interfaces.
* All hardware providers must support mock implementations for cloud-based testing.

## Hardware Integration Rules

* Discovering a hardware device does not grant permission to control it.
* Hardware interfaces are read-only by default during Phase 06.
* Keep real hardware interfaces isolated from simulation interfaces.
* Explicitly report unsupported or unavailable hardware capabilities.
* Do not infer actual RF interference or spoofing solely from communication or positioning anomalies.

## Embedded Linux Rules

* Support AMD64 and ARM64 architectures.
* Prefer minimal runtime dependencies.
* Use least-privilege service accounts.
* Provide reproducible installation and uninstallation procedures.
* Preserve persistent data during software installation and upgrades.
* Keep device-specific capabilities optional.

## Offline Runtime Rules

* Local observation and diagnostic services must not require continuous cloud connectivity.
* Maintain original timestamps and data provenance.
* Historical synchronization must not overwrite newer live state.
* Expired operations must never be replayed.
* Unknown remote device states must not be presented as confirmed healthy states.

## Validation Rules

* Distinguish cross-compilation, architecture emulation, and real hardware validation.
* Never claim real hardware compatibility or performance based solely on simulated results.
* Record actual resource consumption and testing conditions.
* Preserve existing SITL and transport regression tests.
* Report incomplete tests and environmental limitations explicitly.
