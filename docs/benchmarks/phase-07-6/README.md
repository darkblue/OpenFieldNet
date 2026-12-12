# Phase 7.6 software measurements

These are historical processing trials. The recorder and browser smoke checks are separate. No physical Raspberry Pi, external clock, camera or live vehicle is represented.

## Synthetic archive

The two original pre-recovery JSON files were preserved without rerunning the completed measurements. They measure the initial 7.6 implementation before the final clock serialization regression fix. The workload has no ClockEvidence values. A separate smoke check covers that case.

~~~sh
uv run --locked --all-packages python scripts/benchmark_ground.py --hours 1
uv run --locked --all-packages python scripts/benchmark_ground.py --hours 4
~~~

Python 3.12.14 on cloud x86_64, 10 Hz virtual time, synthetic temperature and counter with periodic ALERT, fresh temporary SQLite per trial. FastAPI TestClient invokes the real ground routes in process with authentication stubbed. Each measurement is a single run. Timer uses perf_counter. Duration of the input is distinct from elapsed test time.

| Input | Rows / volumes | Conversion s | Insert s | First page per volume, total s | Full statistics s | All ZIPs s | SQLite bytes | Peak process RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [1 hour](p76-bench-1.json) | 36,000 / 8 | 0.354 | 0.375 | 0.041 | 0.526 | 2.567 | 8,019,968 | 83,564 |
| [4 hours](p76-bench-4.json) | 144,000 / 29 | 1.475 | 1.472 | 0.143 | 2.177 | 10.700 | 32,358,400 | 84,800 |

Row counts and the summed received-field sample counts match each input. PRAGMA integrity_check returned ok for both. The paged reads cover 4,000 and 14,500 rows. SQLite bytes were sampled after import. RSS is process high-water, not per-request allocation. ZIP hashes identify those outputs only. No browser rendering, radio propagation, concurrent writers or long-lived video workload is included. Exports dominated these trials. They remain bounded to one volume at a time.

## Other evidence

- [CI extracts](actions.json) retain the run and job IDs, native candidate artifact IDs, upload digests, topic counts and the short PostgreSQL exercise for 2fd0cef. Its 3.423 s MOCK load was a separate database recovery check. It confirmed retries, withheld confirmation during failure and preserved 1,025 records after reopening. It is not a PostgreSQL implementation of the Ground Review archive.
- [Linux clock](linux-clock.json) contains sanitized observations with a pseudonymous boot ID. The local resolution was 1 ns, accuracy unknown. System time service, Chrony and PTP diagnostics were unavailable. No remote offset was measured.
- [DataFlash inspection](dataflash.json) and [two-log review](history-logs.json) include the same ArduCopter SITL file. Count this file once. The second input is the repository's reclocked TLog. Native simulator CI uses fresh logs with independent hashes.
- [Recorder smoke](recorder-smoke.json) exercised a local Linux resource capture, manual annotation, stop, attachment of the test WebM and TLog, seal, verification, conversion and idempotent SQLite insertion. The initial export failed on a UUID. The corrected export was verified against the same saved sample and bundle manifest. No raw private machine identifiers are published.
- No sustained PostgreSQL campaign, controlled network timing, PPS comparison or physical endurance measurement was run here.
