# Phase 7.7 baseline and implementation plan

The local checkout was clean at 6706861 and its upstream matched. PR #20 merged into main at 0dd6c3f. No open PR at inspection. Baseline Cloud 48972931035, native Edge 48972931022, ArduCopter 48972931047 and PX4 SIH 48972931107 passed. Local pytest passed 136 tests. Four existing Python preview/test servers and the other worktree were left untouched. No video device was present. No bench reports were supplied.

| Boundary | Baseline finding | Acceptance for this change |
|---|---|---|
| Edge recorder, clock and Journal | A synchronous diagnostic may block up to two seconds. Sampling based on completion can drift. SQLite FULL commits are durable but a rejected write, low space and process death need explicit evidence. | Use one isolated clock worker, absolute monotonic slots and separate acquired, skipped and failed counters. Preserve the working ledger after faults. |
| Hardware and GNSS | Serial reads are limited to 4096 bytes per poll. NMEA line audit, quality and unit separation already exist. | Keep original bytes separate and never certify continuous capture from polling. |
| Acquisition archive | 300k events, 290k planned, 72 h and 2 GiB. Conversion splits files after capture. No recorder volume identity or scheduled count. | Cut immutable evidence parts while recording, keep existing safety limits and preserve recovery information. |
| Ground Review and Flight Review | Separate sessions and indexed volume ranges. No automatic cursor switching, exact whole-series summary or whole-series archive. | Require a shared lineage, physical conditions, boot and clock. Use indexed pages and avoid filling gaps. |
| Time and media | TimeAnchor validates uncertainty and drift. RTSP/WHEP is a synthetic source. Eight 64 MiB recordings, HTTP Range, no segment identity or sidecar. | Preserve originals, make OSD optional, mark unknown clocks, bind history only to scoped anchors. |
| Acceptance | Physical Bench correlates LAN reports. Separate Pi evidence tool and no combined experiment index. | Keep explicit software and physical scopes. Retain missing or failed checks. |

Sequence: capture and integrity, indexed series and evidence, integrated monitor, automated trials, release candidate and manual acceptance. No live equipment commands, permission changes or updates to existing bench services.
