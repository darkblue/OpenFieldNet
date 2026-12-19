# Phase 8.3 software acceptance

Version 0.8.3. [Baseline](phase-08-3-baseline.md) · [Operator guide](../deployment/edge-history-lifecycle.zh-CN.md) · [Architecture](../architecture/history-lifecycle.md).

| Scope | Implemented evidence | Limit |
| --- | --- | --- |
| HIST 001–002 | Local and center catalogues, timestamp and message filters, session indexes, cross-volume raw references, per-session field statistics, chart and reported gap evidence, playback controls | The central catalogue covers managed bundles and a separate sampled view. Independent unsynchronized hosts cannot share a trusted clock. |
| HIST 003–005 | Authenticated verified sealed-session ZIP import, deduplication, complete selected-range JSON/CSV, raw/gzip and ZIP exports | 512 MiB per bundle. The existing dedicated readers remain in place for direct protocol and legacy log files. Whole-session binary export. |
| HIST 006–007 | Local leases, guarded age and pressure eviction, recorded intent, retryable completion; isolated center expiry and replay suppression | Center policy covers managed archives and sampled observations. Other legacy stores have their own lifecycles. |
| HIST 008–009 | Configuration plan, explicit service install and enable, actual Linger and both boot-first-valid measurements | Physical Pi pre-login and sustained recording remain NOT_RUN. |
| HIST 010 | New Data Center, local history pages, archive details, first-class samples, import/export, reported per-node storage and retention/audit views | Policy configuration is local deployment configuration; administrator-approved cutoff also has a UI. |
| HIST 011 | Standard versioned install, native workflow exercises 0.8.2 to 0.8.3 and rollback | See exact commit CI and artifact checksums linked from the PR. |

## Storage measurement

[Raw measurements](../benchmarks/phase-08-3/pty-storage-comparison.json). Linux AMD64, 8-second inputs, GNSS 115200, CRSF 420000 and MAVLink 115200. Both versions ran each recorder alone and all three in parallel using the same test data and compact GNSS index. Both versions matched the input bytes. The instrumented runs for system calls were separate from the latency samples.

| Parallel metric | 8.2 | 8.3 |
| --- | ---: | ---: |
| Total original bytes | 520,310 | 520,310 |
| Write/sync syscalls across traced producers and recorders | 65,059 | 35,230 |
| fdatasync calls across traced processes | 174 | 64 |
| Worst raw read-to-sync | 494 ms | 1,038 ms |

The short 8.3 parallel trial passed the five-second software target. Raw latency increased with the longer batch window. Neither the syscall trace nor /proc IO accounts for physical flash write amplification. Actual UART, USB driver behavior, system startup, SD and SSD behavior, 24/72-hour endurance and hard power loss remain NOT_RUN. CI artifact verification and physical acceptance are separate.

The local unmodified baseline first hit the installer disk safety reserve in two tests. Those tests passed in the candidate's clean-space run. Existing Starlette compatibility warning is retained in the logs.

The first native run reached the offline setup trial on both architectures. It still expected the old CRSF status for a newly installed service. The candidate asserts that GNSS, CRSF and MAVLink all report DISABLED and continues the software-only acquisition trials after checking that default.
