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
References
- https://eclipse.dev/paho/clients/python/docs/
- https://github.com/eclipse-zenoh/zenoh-python
- https://docs.px4.io/main/en/config/safety
- https://docs.px4.io/main/en/flying/geofence