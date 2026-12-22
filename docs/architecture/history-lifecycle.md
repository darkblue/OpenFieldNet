# History lifecycle

The edge session envelope is a bounded ZIP with a manifest, independent SHA-256 entries, original segment seals, receiver and build metadata and a derived JSONL projection. Only closed, digest-verified sessions can be exported as complete. The upload path bounds bytes, rejects unexpected and duplicate members, and never extracts supplied path names. The center verifies the original seal chain, builds an independent range index, and syncs the original ZIP and index before registration. Repeating the same archive is idempotent. A different archive claiming the same node, protocol and session conflicts.

The catalogue stores scope, time range, node, device, protocol, experiment, optional protection tag, clock and build metadata. Samples remain in EdgeArchive with a separate query and complete selected-range export. Archive readers take a shared lease. Whole-session raw exports preserve the original wire bytes. Structured time and topic slices preserve original times and provenance. Legacy logs, recorded video and geospatial exports retain their respective review routes.

The writer uses bounded sequential batches and separately tracks raw and SQLite watermarks. The raw watermark advances after both stream and timestamp-index synchronization. The derived worker receives only synced raw chunks. The original sidecar supports rebuild after interruption. Scheduled rollover preserves the serial reader and queue. It records the previous session identifier and preserves the raw evidence if a reported frame straddles that boundary.

Local reclamation obtains an exclusive lease, verifies the seal, records durable intent, retires the folder, deletes its derived records and unlinks the quarantined files. Completion is retryable. SQLite can reuse free pages without an immediate vacuum. Explicit local-only retention is independent of central custody. Ordinary Edge SQLite events have bounded confirmed-row expiry and preserve pending delivery.

Center archives expire under the center's policy and keep a metadata tombstone. Center samples expire in bounded indexed batches. A stored cutoff suppresses late arrivals from the expired history class. MQTT ACK of an expired sample terminates retry. No operation traverses to an edge filesystem.

[ADR 0026](../adr/0026-recorder-lifecycle.md) · [Operator guide](../deployment/edge-history-lifecycle.zh-CN.md)

## Phase 8.5 验收取证

独立历史同步保留 SQLite 最旧待处理顺序和应用层持久化确认。诊断提供最早待确认时间。中心采样与完整原始分卷的覆盖范围不同；只在实际封存清单和摘要完成核对后确认完整归档。报告增加台架起止水位证据和脱敏清单，开机、异常退出、真实断电及真实设备长期试验各自判定。五秒为应用层目标，应从实际同步与独立数据源证据核对缺口。

[现场验收手册](../deployment/phase-08-5-hardware-acceptance.zh-CN.md)
