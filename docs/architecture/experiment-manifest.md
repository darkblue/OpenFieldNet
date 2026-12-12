# Experiment manifest and monitoring boundary

The experiment UUID identifies a collection. It conveys neither authority nor synchronization. The same record can have a raw source, a sealed capture and several derived versions.

~~~text
Private Linux journal ──► events.jsonl + segment hashes ──► inspect JSON
       │                                  └─────────────► GroundRun volumes
       └─► status.json ──► local viewer only
Receipt + reviewed endurance + manual evidence ──► acceptance.sqlite
Ground / LAN / historical logs / media ──► read-only experiment manifest
USB desktop ──► external FFmpeg ──► private MediaMTX ──► WHEP viewer + local OSD
~~~

## Capture

One clock worker runs separately from monotonic sample slots. A logical timeout invalidates the observation without cancelling the system call. Device polling, SQLite commits, volume writes and disk checks remain synchronous. There is no sampling backlog queue. Missed slots are counted instead of backfilled. A read error can count as an acquired diagnostic sample with an error. Serial reads are limited to 4096 bytes. Preserve independent originals for continuous sensor claims.

Each status snapshot is advisory. The browser needs two advancing counts in one session and marks the recorder stale after three intervals, at least three seconds. Cumulative counts and last update remain labelled. A selected edge_pi_bench JSONL is inspected separately at its first and last 64 KiB. Its service samples expire after three intervals, at least six seconds. Mount only trusted read-only paths. The operator associates the service file with the displayed node. A growing movie file is evidence of writes only. Neither a video picture nor a green process status establishes clock accuracy.

Physical volumes use acquisition UUID, boot ID, device, build, index, sample slots, times, error counts and digest. The portable copy carries the canonical events and segments.json. Inspect replays the hashes of the original sample lines without duplicating the per-part files in the ZIP. An interrupted tail remains evidence. Preserve pending files and the working directory. Never restart into that directory.

## Archive API

- GET /api/v1/review/acceptance lists experiments with submitted reports. GET /api/v1/review/acceptance/{experiment} reads the joined manifest, including archives submitted separately.
- POST /api/v1/review/acceptance/{experiment}/{role} requires an operator and one JSON file up to 128 KiB. Roles are pi4-mobile, pi4-fixed, pi3-observer and windows. The store has a 2048-report cap. A matching byte digest is idempotent. Different bytes at an occupied key return 409. Preserve superseding evidence under a new experiment.
- Use installed openfieldnet-build.json, recorder inspect JSON, re-evaluated Level 4 summary and separate manual checks. Receipt and duration reports rely on operator selection of the experiment and board. The archive stores selected fields and hashes. Keep original files separately. Manual summaries are declarations, not signatures.
- Each node needs its own receipt, capture, matching resource archive, endurance and clock report. Check capture session, boot, build, evidence hashes and declared part counts. Require independent physical LAN reports, a mobile camera result, Windows clock, Xbox USB and Bluetooth and both GUI reviews. A repeated evidence identity, inconsistent packages or incomplete sets must not pass. FAIL takes precedence over BLOCKED. All required checks must pass. A wholly untested set is NOT_RUN, otherwise incomplete evidence is PARTIAL.
- Preserve the difference between diagnostic clock state, independent clock measurements and historical mapping. A manual report with unknown uncertainty cannot pass clock verification. It never supplies playback anchors. See [time evidence](time-evidence.md).

The authenticated viewer can download manifests. Treat locations, boot IDs, hardware and media as sensitive. Review originals before import. Restrict access to one trusted experiment team. No endpoint publishes data to operations or live state.
