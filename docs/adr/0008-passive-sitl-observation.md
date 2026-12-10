# ADR 0008 · PX4 SIH observation and MAVLink boundaries

Use PX4's CPU-only SIH mode for the first external backend. Keep the deterministic Python world and its evaluator contract. The external process exposes capabilities and process health independently because it runs on a separate clock and provides observations without evaluator truth.

The simulation-only pipeline is PX4 → loopback UDP ingest → MQTT 5 over mTLS → center and an independent send-only loopback UDP GCS gateway. An optional Compose overlay uses a private network, a dedicated broker and distinct certificate principals. UDP sockets never publish a Compose host port. The collector accepts a fixed system/component identity and a telemetry allowlist. No control topics, serial interfaces or write-back destinations are involved. The source identity is the broker certificate principal and the gateway trusts only the exact raw topic. System and component numbers are observed fields.

The MQTT application payload is the complete wire frame. Pymavlink validates known dialect frames and supplies the original byte buffer. An unsigned CRC-valid frame has transport integrity only. Signed frames keep their signature bytes and are marked unverified because this integration has no MAVLink signing key. Separate message-specific observations carry explicit time basis, units and position datum. Boot and GPS timestamps never replace the receiver UTC timestamp.

Use an additive center archive for bounded history, distinct from existing patrol telemetry and state. Replay reads the archive through the viewer HTTP interface. It cannot publish a raw topic or change live state. Short-window duplicate counts distinguish suspected duplicate arrivals from unique frame content; MAVLink's 8-bit sequence is not a globally unique ID.

Acceptance includes a real MQTT/TLS byte round trip, a real PX4 SIH source and at least one actual third-party reader observing the same source, corruption and retained-frame rejection, replay isolation, and regression coverage for the core system. Software-network experiments are reported in their measured environment.

Pymavlink is a dynamically installed LGPLv3 dependency; it is unmodified. PX4 is an independently built BSD-3-Clause process. Third-party GCS software remains an external application. Review redistribution obligations before publishing bundled runtime binaries.
