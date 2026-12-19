# ADR 0026 — Sealed session custody and independent retention

A session is the eviction unit. Existing wire segments, timestamp indexes and session formats remain readable. Derived frames are rebuildable. Local readers lease the session directory with a shared lock. Retention verifies the seal, takes an exclusive lease and durably records an intent before moving the folder out of the readable namespace. It removes the derived rows and quarantined files idempotently. Interrupted intents can be finished without reopening a retired session. Ineligible and protected records do not become eligible under pressure.

Auto-delete remains false on upgrade. Explicitly enabling the local policy is consent to age-based eviction of locally sealed data, including local-only data. Early eviction is separate consent. Center storage and retention have independent settings and never issue a deletion instruction to an edge node. Center sample receipts never assert full-file custody.

Only acquired timestamps join an existing replay track. Missing files or a clock discontinuity remain visible. Application synchronizations measure from receiver read completion to raw and timestamp-index sync. SQLite may lag and exposes an independent watermark. A software trial cannot certify storage-controller behavior during power failure.
