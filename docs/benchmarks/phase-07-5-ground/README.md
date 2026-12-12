# Ground archive · bounded cloud smoke run

[Measured output](cloud.json) was collected on Linux x86_64, Python 3.12.14, at revision 892be30. Run from the repository root with uv run --locked --all-packages python scripts/benchmark_ground.py. This test uses FastAPI TestClient, a temporary SQLite file and no network or authentication overhead. The test body repeats the synthetic circuit with a monotonic one-second cadence. No physical sensor, radio, browser or video was measured.

| Operation | Observed wall time (s) | Size in bytes |
|---|---:|---:|
| Import 20,000 records | 0.7237 | 8,271,940 input |
| Full analysis and overview | 0.6676 | 2,638,427 output |
| Indexed read of 500 rows at offset time 18,500 s | 0.0191 | 212,967 output |
| Evidence ZIP | 2.1842 | 1,705,925 output |

5,686 points survived overview reduction including event neighbors and changes in field availability. SQLite occupied 19,722,240 bytes. Peak process RSS was 237,900 KiB including client and server objects. The benchmark measures one sequential pass, with no percentile or sustained load claim. The ZIP is generated in memory. The data supports keeping archive and export work on the center, retaining the upload cap and bounding simultaneous exports. It does not establish capacity on Raspberry Pi, PostgreSQL or concurrent clients.

At this observed density 32 similar sessions would occupy roughly 602 MiB in SQLite before backup, media and temporary overhead. This is a derived sizing illustration, not a quota in bytes. Different field density, events and labels change both response size and memory. No data was deleted from the deployed archive.
