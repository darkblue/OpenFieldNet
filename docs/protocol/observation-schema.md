# GroundRun v1

Phase 7.6 adds optional fields. See the [archive](../architecture/extended-history-archive.md) and [clock contract](../architecture/time-evidence.md). series_id, part, epoch, topic, converter, config_sha256, log_sha256, original_session and evidence_files trace separate outputs. raw_index references the provider report or NMEA input line. quality is independent of fix and valid. Signal ID, constellation and satellite identity describe receiver reports. sigma_lat_m, sigma_lon_m and sigma_alt_m are reported uncertainties. A clock can accompany a resource observation. CLOCK_CHANGE, MIDNIGHT and LEAP_SECOND preserve time boundaries.

Normative definitions live in packages/protocol/src/ofn_protocol/ground.py. See [synthetic example A](../../fixtures/flight-review/ground-a.json) and [example B](../../fixtures/flight-review/ground-b.json). The import is one UTF-8 JSON object, without extra fields. Missing optional values stay null or absent. Never replace a missing measurement with zero. Do not include secrets or personal identifiers.

| Scope | Fields and meaning |
|---|---|
| Identity | schema_version 1, nonzero experiment and session UUIDs, kind, hardware, source, environment. A session represents a single device, source, clock and installation condition. |
| Provenance | STATIC_BENCH and GROUND_MOBILE_OBSERVATION require git_commit, build_id, started_at, ended_at, mounting, observation_height_m and evidence_scope. Other kinds are SYNTHETIC_SOFTWARE_ONLY, SITL and RECORDED_DATA. The separate evidence_scope uses the BenchReport classifications, including PHYSICAL_LAN_SYNTHETIC_PAYLOAD. A declaration does not verify a physical test. |
| Conditions | firmware, gnss_id, band, receiver_id, receiver_protocol, receiver_unit, network_interface, transport and network_unit. Raw RSSI units are dBm, dB, percent, raw or UNKNOWN. Store a change in another session. |
| Time | basis is utc (Unix seconds), unix, center_receive, gps, presentation, simulation, monotonic, flight_boot, receiver_utc_unverified, utc_time_of_day or unknown. Each observation has nondecreasing numeric t in seconds (an ordinal for untimed records) and optional timestamp preserving source text. gap_s is positive, at most 3600. clock_quality labels the source. Up to eight anchors carry t, offset-aware utc, uncertainty_s and source. Do not guess dates from time-of-day. |
| Geodesy | valid must be true to plot lon and lat in WGS 84 degrees. altitude_m uses altitude_reference MSL, AGL, RELATIVE, ELLIPSOID or UNKNOWN, with a separate vertical_datum label. |
| Motion | ground_mps, air_mps, heading_deg, course_deg, roll_deg, pitch_deg, yaw_deg. Ground speed, air speed, heading and course are independent. |
| Navigation | fix, satellites_visible, satellites_used, hdop, vdop, accuracy_m, horizontal_accuracy_m, vertical_accuracy_m, satellite, constellation and cn0_dbhz. No metric is reconstructed from satellite counts. |
| Receiver | receiver_rssi, lq_pct, snr_db, receiver_status, failsafe. Only authorized historical evidence. No receiver commands. |
| Network | network_status, network_rssi, rtt_ms, received, missing, duplicates, reordered, aoi_ms and queued. Both status fields accept CONNECTED, DEGRADED, DISCONNECTED or UNKNOWN. |
| Resources and events | cpu_pct, rss_bytes, temperature_c, storage_bytes. event is STOP, RESTART, GAP, VIDEO, NOTE, ALERT or PHASE. note is a short public label. videos lists recorded media UUIDs. log_sha256 identifies an input artifact. |
| Derived | i is the archive ordinal, segment a segment identifier and flags the observed or derived events. These fields are output only. |

## Review API

Paths below start at /api/v1/review/ground. Use an authenticated session in the private Review environment. Do not expose the API or database directly to the internet.

| Method | Resource | Result |
|---|---|---|
| POST | collection, /examples or /logs/{log_id} | Operator imports a raw GroundRun, the two fixtures or an independent topic projection using optional topic and epoch query fields |
| GET | /logs/{log_id}/topics | Available topic and epoch pairs with sample counts |
| GET | /series/{series} | Volume ranges overlapping inclusive start and end |
| GET | collection or /{session} | Metadata list or summary, plan reference and sampled points |
| GET | /{session}/samples | Indexed raw row page, start/end seconds inclusive, offset 0–20000, limit 1–500 |
| POST | /{session}/plan | Operator attaches one read-only QGC Plan or WPL document |
| GET | /{session}/export/{filename} | One allowlisted export, optional inclusive start/end |
| GET | /summary.csv | Repeat ids query parameter for up to six session UUIDs |

The existing POST /api/v1/review/flight accepts source ground:{session}. Input clocks of compared sessions remain independent. Neither the source artifact nor a derived track enters live state. The raw retained document is hashed separately from exported derivatives.
