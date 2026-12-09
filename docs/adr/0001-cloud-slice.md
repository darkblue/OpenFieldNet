# 0001 · Cloud telemetry bootstrap

Accepted for steps 1–3. The existing repository has an Apache-2.0 license and no application. Preserve the supplied AGENTS.md. Publish the requested source on a feature branch. The demo runs on an existing cloud development computer.

Build one read-only path with three synthetic identities, private MQTT 5 mutual TLS, an immutable event table, a latest-state projection, a viewer session and same-origin WebSocket snapshots. Use a deterministic trajectory per device. A durable simulator generation counter orders sessions independently of wall clocks. Only one simulator process owns the demo identities. Database commits precede visibility. Limit replaceable state traffic and count rejected or dropped samples.

Acceptance requires an advancing sequence from each device on the map, persistence across API restart, isolation between publishers, authenticated reads, visible offline age, and documented results. Broker TLS provisioning, ARM wheels, nested container capabilities and cloud preview authentication need independent verification. Stage 4 adds authorized simulated operations, durable audit and fault controls. Station, media and terrain services follow with their own contracts.

The first-stage supplement adds two fixed station processes and one mobile station process. Each has its own certificate, SQLite WAL journal and volume. The six sources share one synthetic map; station coordinates describe the station itself. The center authenticates to PostgreSQL with a non-superuser role owning only its application schema. The initial cloud repo carried only LICENSE, so CODEX_PROMPT.md records the provided conversation brief and AGENTS.md preserves the uploaded file byte-for-byte.
