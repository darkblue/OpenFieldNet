# Phase 7.5 extension · Ground mobility review

## Baseline and choices

The work started from 56346d8 after PR #18. The previous bench correlated three LAN reports and archived aggregate communication evidence. It did not associate a moving logger, positions and independent diagnostics. Flight Review already had an offline timeline, recording anchors and MapLibre. Its continuous path could connect samples across a missing fix. Log Review already parsed ULog, DataFlash and TLog. Coverage Lab and Communication Quality remain independent of ground location files. The original 114 Python tests passed before the extension.

The extension adds a bounded archive, immutable session IDs, GGA and bench report conversion, a shared map surface, a separate segmented trajectory layer, a multi-session statistics table and historical export. No new hardware dependency, control permission, live ingestion route or predictive coverage layer. [Decision record](../adr/0020-ground-evidence.md) · [Observation model](../protocol/observation-schema.md) · [Archive design](../architecture/geospatial-review.md) · [Comparison method](../architecture/multi-run-analysis.md)

## Software evidence

Local Linux tests used Python 3.12.14 and Chromium with software WebGL. The isolated browser server ran the real API, SQLite, simulation lab and compiled Dashboard, with MQTT ingest stubbed. Local pytest passed 122 tests. Ruff, formatter, mypy and Dashboard build passed. The existing Starlette TestClient deprecation and Vite bundle-size warnings remain. The browser review suite passed nine tests. The PNG assertion was also run after adding statistics to snapshots.

| Requirements | Result and evidence |
|---|---|
| V01–V05 | PASS in synthetic Chromium and API tests. Checked zero-speed color, altitude datum, event list, missing coordinates, direct map click at t=9 and time selection at t=31. |
| V06–V09 | PASS on GGA checksum and HDOP, archived TLog fields, independent signal tables, percentile arithmetic and separate receiver rows. |
| V10 | PASS. Unknown clock produces no aligned playback start. |
| V11–V13 | PASS on XML/JSON parsing, separated CSV headers, segment counts, AGL exclusion from GPX elevation and summary consistency. External schema certification not performed. |
| V14 | PASS on 2,100-row anomaly and page tests plus the [20,000-row measurement](../benchmarks/phase-07-5-ground/README.md). |
| V15 | PASS for member SHA-256 checks, source digest and KMZ content. Hashes do not establish authorship. |
| V16 | PASS on simple QGC Plan and WPL 110 read-only references. WPL 120 header support shares the parser. Complex items and unsupported frames are not projected. |
| V17–V19 | PASS on authenticated offline routes, unmodified live projection, regression tests and rejection of mission and predictive-map export names. |
| V20 | NOT_RUN for a real vehicle report. A synthetic BenchReport conversion and idempotent session ingestion passed. |

[Cloud CI](https://github.com/darkblue/OpenFieldNet/actions/runs/48936540910), [native edge jobs](https://github.com/darkblue/OpenFieldNet/actions/runs/48936540836) and [ArduCopter SITL workflow](https://github.com/darkblue/OpenFieldNet/actions/runs/48936540796) succeeded for 892be30. The final software revision 4f2229a, including PNG statistics and offline templates, also passed [cloud acceptance and PostgreSQL](https://github.com/darkblue/OpenFieldNet/actions/runs/48936902698), [AMD64 and ARM64 edge](https://github.com/darkblue/OpenFieldNet/actions/runs/48936902581) and [ArduCopter SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48936902735). Cloud ARM64 is separate from physical board acceptance.

## Physical evidence and remaining work

G01–G10 and G15 are NOT_RUN. G11–G13 passed with synthetic software evidence only. G14 passed for the supported internal file subset and remains NOT_RUN in both third-party GUIs. All physical outcomes including Pi stability, vehicle power, authorized receiver data, GNSS, camera, Wi-Fi and flight logger files require actual per-session evidence. No current long-running Pi experiment was interrupted.

[Chinese trial procedure](../deployment/phase-07-5-ground-mobility-test.zh-CN.md) · [Export and client compatibility](../deployment/history-export.zh-CN.md)

The existing parser caps and potentially sampled log projections remain. No new GCS GUI verification, Parquet writer, 3D renderer or automated narrative report is claimed. Next collect a stationary baseline and separate field sessions. Confirm the time anchors and receiver units from those files before assessing comparisons. Retain the original evidence separately.
