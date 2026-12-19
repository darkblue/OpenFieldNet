# ADR 0025 · Unified passive observations

Independent recorders keep their own ports, journals and rebuildable SQLite indexes. The MAVLink adapter uses the existing pymavlink dialect and normalization without a send endpoint. Use the shared serial owner even for synthetic PTYs. A new installation template leaves MAVLink disabled until an operator opts in.

Use local export windows for full structured history and raw custody. Only bounded summaries and allowlisted structured samples enter the existing opt-in TLS EdgeArchive. MQTT delivery acknowledgements continue to follow SQL commit. Center statements have separate modes for current summary and historical search. Sequence/offset deduplication remains independent of publisher delivery retries. Raw byte files and RC channel values remain local. Media, actuation and simulation routes remain separate.

UI uses the existing per-protocol viewers and a local review page. Same node and boot plus overlapping monotonic observations permit joint playback. UTC and device timestamps remain evidence with unknown uncertainty where unmeasured. No cross-host time offset is inferred. An optional lossless copy of sealed bytes and a compact profile for derived indexes do not alter authoritative raw evidence.

Order implementation as recorder and release gate, shared registry and center query, shared browser workbench, performance comparison and hardware handoff.
