# 0021 · Immutable volumes and scoped clock evidence

Accepted for Phase 7.6.

A random conversion ID allowed repeated uploads of one receiver log to appear independent. A single time-of-day clock also cannot distinguish dates or devices. Preserve original bytes and use versioned deterministic topic and epoch projections with per-volume sessions. Keep existing GroundRun validation, offline authorization and the map/replay engine. Explicit time evidence gates cross-source review.

An SQLite series index and small immutable JSON volumes keep the existing reader and edge installation compatible. The cost is duplicated indexed data, volume boundaries and one export per volume. PostgreSQL remains the live history store. A second archival service would add migration and operational cost without measured demand. Evaluate partitioned Parquet with DuckDB on the center only after testing representative repeated scans, type fidelity, memory and retention. Neither is an edge dependency.

Software experiments can demonstrate storage integrity and clock rules. Independent timing accuracy, physical sensor completeness and application compatibility require separate evidence.
