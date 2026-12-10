# ADR 0010 · Keep MQTT and isolate Zenoh experiments

MQTT stays the default for device nodes and the center. The existing node identities, MQTT subscription semantics, deployment path, audit and live projections are verified. Loopback comparisons found different latency tails across protocols and sampling runs; they do not establish a wider deployment advantage.

Keep wire bytes in the Transport envelope. A capability declaration communicates broker or router semantics, whether query is supported, and whether MQTT QoS applies. Never use transport-layer acceptance as an application or durability acknowledgement. A replay marker is preserved through historical input and checked at the telemetry, station and GCS live boundaries.

Zenoh has a distinct optional wheel and experiment profile. Use a separate CA, mutual TLS, role-specific key expressions, explicit remote-only delivery and default-deny router ACL. A queryable can expose an experiment snapshot, without implying broker retention or a replay-to-live path. Native UDP/TCP experiments use loopback and the existing MAVLink parser for byte stream framing.

Store raw MAVLink separately from structured data. Use JSON for readable analysis and established operational schemas. The recorded typed Protobuf comparison provides a candidate compact encoding for a future tightly versioned edge schema.

[Phase 05 evidence](../reviews/phase-05-review.md)
