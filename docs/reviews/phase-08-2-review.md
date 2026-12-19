# Phase 8.2 review

See [baseline and first failing test](phase-08-2-baseline.md), [ADR](../adr/0025-unified-observation.md), [schema and architecture](../architecture/telemetry-observation.md), and [hardware manual](../deployment/multi-protocol-bench.zh-CN.md). Supported version is 0.8.2. Existing GNSS/CRSF archives and center route names remain supported.

| Requirement | Software evidence | Limits |
| --- | --- | --- |
| 001 | Installed passive MAVLink reader, fixture v1/v2, bad CRC/unknown frames, raw checks, SIGKILL | UART and USB hardware NOT_RUN |
| 002–004 | Three recorders run at once over separately allocated PTYs. Local diagnostics expose protocol status and sampled evidence. Legacy views retained. | Real user-service boot NOT_RUN |
| 005 | Authenticated archive query with protocol/session/type/time/keyset filters and SQL dedup. Late history cannot update current summaries. | Center stores sampled fields and local raw references |
| 006–007 | Existing views and local import, timeline, SHA verification, CSV/JSON. Different boot labels remain UNKNOWN. | Center and local raw custody are separate. Shared trusted cross-host time is unavailable. |
| 008 | Paired workload below. Gzip export round-trip and compact rebuild covered. | Neither experiment models SD-card wear or actual power loss. |
| 009–010 | Native CI requires isolated installs, three concurrent PTYs, rollback and exact artifact audit. PR lists final CI and hashes. | Physical UART, drivers, 24/72 h and real turn-up NOT_RUN |

## Storage experiment

[Measured JSON](../benchmarks/phase-08-2/parallel-pty-comparison.json). Synthetic AMD64 workloads, 20 seconds each. GNSS and MAVLink were set to 115200 baud and CRSF to 420000 baud. The only profile change was compact GNSS derived rows. File sizes after sealing and WAL peaks, byte counts, write bytes, CPU, peak RSS and p50/p95/p99 latency are included.

| Metric | Full GNSS index | Compact GNSS index |
| --- | ---: | ---: |
| GNSS wire bytes | 230,375 | 230,375 |
| GNSS SQLite bytes | 3,645,440 | 3,080,192 |
| GNSS max read-to-commit | 893 ms | 884 ms |
| CRSF raw bytes retained | 840,000 | 840,000 |
| MAVLink raw bytes retained | 230,400 | 230,400 |
| Optional gzip GNSS, CRSF, MAVLink | 14,652 / 326,669 / 30,968 bytes | same |

Both runs retained identical wire bytes and measured all three commit maxima under one second. This short run does not resolve the Phase 8.1 latency exceedance under load. Sealed copies are additive and all raw files are kept.
