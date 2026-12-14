# Phase 7.7 measurements

Single x86_64 Linux cloud runs with Python 3.12.14, temporary SQLite and FastAPI TestClient. The 24 h case used 62,852,391 raw bytes plus derived parts, a 196,550,656-byte database, transient WAL and ZIP space. Budget at least 1 GiB free for this workload. The input carries synthetic temperature, a counter and periodic alert at 10 Hz.

~~~sh
for n in 1 4 24; do
  uv run --locked --all-packages python scripts/benchmark_ground.py --hours "$n"
done
uv run --locked --all-packages python scripts/benchmark_recordings.py
~~~

| Synthetic hours | Rows / parts | Import s | Two concurrent cross-boundary queries s | Temperature series ZIP s | Individual ZIPs s | Wall s | Python peak RSS KiB |
|---|---|---|---|---|---|---|---|
| [1](1.json) | 36,000 / 8 | 0.416 | 0.070 | 0.652 | 2.489 | 4.904 | 102044 |
| [4](4.json) | 144,000 / 29 | 1.529 | 0.197 | 2.233 | 10.714 | 19.694 | 94880 |
| [24](24.json) | 864,000 / 173 | 8.740 | 1.067 | 12.984 | 61.006 | 114.977 | 101532 |

Each caller crosses offset 4998. All three count checks found zero missing rows and integrity_check returned ok. Statistics and individual exports visit every part. Paging measures the first 500 rows per part. CPU seconds are process time. The callers share one process. Import and export run in sequence. More densely populated fields can hit byte quotas earlier. Network, browser, device capture and hard deadlines are outside this workload. The CI PostgreSQL reliability check covers a separate ingestion path.

[Recorded media](media.json) used FFmpeg 7.1.5 to generate two 1,800 second VP8/WebM files at 96×64, two fps. ffprobe counted 3600 frames each. Uploads preserved SHA-256 and both suffix requests returned HTTP 206. Wall time of 2.59 s includes accelerated generation, decode and in-process API work. RSS is the Python parent only. Real-time UVC performance and continuous one-hour browser playback remain unmeasured.
