# Phase 8.2 baseline

Audit base is main 117eee1. PR #27 is an ancestor at 09e2f55 and PR #28 is the merge tip. VERSION is 0.8.1 and DEVELOPMENT_PHASE is 8.1. Public releases are 0.8.0-preview.1 and .2. The first 0.8.1 native main run 50494359298 passed. Main Cloud, ArduCopter, PX4 and transports passed. Schema 3 release manifests distinguish technical stage, software, build and capability. GNSS and CRSF capabilities derive from installed code and native trials.

`UV_NO_SYNC=1 UV_CACHE_DIR=/workspace/scratch/uv82 make test` returned 301 pass and one fail on this base. The failing test was test_replay_does_not_modify_sealed_capture. The short synthetic CRSF fixture returned FAIL before the index-rebuild assertions. No physical equipment was involved.

| Area | Existing | Phase 8.2 gap |
|---|---|---|
| acquisition.py, gnss_store.py | Read-only tty ownership, boot/host clocks, raw and timestamp sidecars, bounded queues, SQLite worker, digest and recovery | Common state/adapters for MAVLink and smaller derived indexes |
| gnss_cli, gnss_stream, crsf_cli, crsf_stream | Independent services and capture, decode, local read-only exports, synthetic and physical acceptance levels | Shared history envelope and unified status |
| hardware.py, runtime.py | Mock or passive Linux source, optional MQTT edge journal, local authenticated diagnostics | Existing read-only MAVLink hardware sample is not an independent raw journal. Recorder summaries are protocol-specific. |
| ofn_mavlink serial_input and frames | Passive pymavlink decoding and SITL allowlists. Serial samples cap at 16 per read. SITL and serial are distinct. | Standalone recoverable MAVLink v1/v2 capture preserving unknown raw bytes |
| Center EdgeArchive | TLS ACL routing, bounded queue, UUID deduplication and ACK after transaction, node history | Protocol/session/type/time query and freshness semantics separate from replay |
| Dashboard | GNSS/CRSF local viewers, MAVLink Inspector for SITL, GroundMonitor diagnostic evidence, FlightReview/ExperimentArchive and EdgeManagement | Unified entry, paged center query and same-boot local multi-source review |
| Hardware | Separate PTY and CI evidence | Actual serial drivers, Pi 3B/4B, unattended startup, physical power loss and 24/72 h remain NOT_RUN |
