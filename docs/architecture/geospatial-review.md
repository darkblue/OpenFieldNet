# Ground review architecture

The archive is part of the optional Review profile. The API reuses its session checks, operator permission and private storage volume. Reads require a signed-in viewer or operator. Only operators can insert sessions and attach plans. The archive has no MQTT publisher, operation dispatcher or live projection writer.

~~~text
GroundRun v1 / existing parsed log / GGA or BenchReport converter
  → size and schema checks → immutable SQLite BLOB + (session,t,index) rows
  → full-session statistics and segment IDs
    → ground:<session> → Flight Review playback clock and video anchor controls
    → bounded overview → ReplayMap, event list and per-unit plots
    → raw row pages or interval → open reference files + evidence ZIP
~~~

An experiment groups independent sessions. The original byte digest makes a second identical upload idempotent. A second body for that session returns 409. The SQLite write lock covers quota checking and insertion of the raw document and index. A passive plan is attached once. Detail and export verify the raw digest. Raw imported logs and media stay in their existing archives. The index is a derived copy. Time-ordered row pages use inclusive seconds and a stable tie break by input index.

## Motion and time

Only an explicitly valid WGS 84 position enters the map. An invalid record, declared GAP, restart or interval longer than gap_s splits segments. Distance sums consecutive valid pairs within each segment using a sphere of radius 6,371,000 m. This is a historical horizontal estimate. Zero ground speed at both ends of a valid interval contributes to stopped time. Position loss appears in the event list without a fabricated coordinate. A restart with a clock rollback requires a new session. No smoothing, terrain correction, radio heat map or automatic route generation is performed.

The primary session is the local playback reference. Unknown clocks support manual inspection only. An experiment UUID supplies no time transformation. Comparison paths show positions only. Raw anchors retain source and uncertainty. Synchronization of another log or video still requires the existing explicit Flight Review mapping. Boot seconds, UTC seconds and seconds since midnight are distinct.

The shared MapLibre component uses an offline background. The overview retains flagged rows, their neighbors and field-presence boundaries in addition to a stride targeting 500 rows. It can exceed 500 up to the 20,000-row import ceiling. DOM labels are capped at 48. Time controls use the existing sampled track, while event selection uses original times from the ground overview. Numeric curves break at missing values and segment boundaries. Ground summaries and exports always read the full selected records.

## Capacity

Existing log import stays at 16 files of at most 8 MiB each. Its parser limits, including ULog topic sampling, still apply before projection. Ground Review has a separate [7.6 ceiling](extended-history-archive.md) of 256 volumes and 512 MiB raw in aggregate, 8 MiB and 20,000 rows each, six selected sessions, 500 rows per page, and a 512 KiB / 2,000-item reference plan per session. Allow disk space for raw bytes, row index and SQLite journals. The [cloud measurement](../benchmarks/phase-07-5-ground/README.md) shows why export is single-flight per API process. An export collision returns 429. No automatic deletion or expiry. Back up the Review volume with the service stopped or use an SQLite-consistent backup.

The current design recomputes statistics on demand. Partitioned Parquet per session with DuckDB scans could reduce repeated full reads in larger archives. Retain source hashes and measure memory, unit fidelity and ARM dependency cost before adding either. PostgreSQL holds live history separately. No new geospatial extension or media storage is required.
