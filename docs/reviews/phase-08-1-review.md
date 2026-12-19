# Phase 8.1 review

## Baseline

Fetched latest refs and tags. Main and merged PR #27 resolve to 09e2f55. VERSION 0.8.0 and DEVELOPMENT_PHASE 8.0.1. Preview.2 is a published prerelease at audit time. The phase branch starts directly at main. Reviewed AGENTS, CODEX_PROMPT, README, changelog, limitations and the serial, recorder, clock, service, package and publishing code. GNSS has PTY and native build evidence. Physical board, driver, boot and power-cut evidence remains pending. Repository search found no CRSF decoder. All captures inherit passive hardware scope and opt-in services.

Baseline `make test` first encountered the sandbox read-only uv cache. With `UV_NO_SYNC=1 UV_CACHE_DIR=/workspace/scratch/uv81`, 289 passed in 21.83 s with one pre-existing Starlette deprecation warning.

## Architecture and implementation order

[ADR 0024](../adr/0024-passive-crsf-acquisition.md) records module boundaries, license provenance and the staged implementation. Serial acquisition and journal are shared. CRSF decoding, CLI, history view, instance directory and service are protocol-specific. Normal Edge reads only summary state. Release evidence links the installed CLI tests to the native manifest.

## Acceptance matrix

| Items | Software acceptance | Physical acceptance |
| --- | --- | --- |
| 001–002 | Baseline and ADR reviewed. GNSS wire, index and integration regression retained. | — |
| 003 | O_RDONLY, exact Linux termios2 readback at all four rates, rejection, exclusive PTY readers and simulated reconnect. | NOT_RUN for actual UART and USB driver combinations. |
| 004–006 | Fixed frames, randomized chunks, CRC, malformed lengths, unknown frames, bounded buffering and raw channel/link fields. | Device-specific enums and antenna capability remain unknown. |
| 007 | Byte equality, SQLite contention, low space, malformed tail, two recovery passes, sealed digest verification and rebuilt index. | NOT_RUN for physical power loss. |
| 008 | Host read times with Boot ID, generation, clock steps and same-boot overlap. | Cross-device synchronization evidence unavailable. |
| 009–010 | Installed CLI and separate service definition. Upgrade locking and package feature gates. | NOT_RUN for linger, USB disconnect and unattended boot. |
| 011–012 | Local paged import, plotted signals, source labels, clock guard and summary diagnostics. | — |
| 013–014 | Tests and private Level 0–5 report format. Software PTY only. | Levels 0, 3 and 5 need boards, authorization and receiver. |
| 015 | 30-second synthetic paired workload. See measured storage and latency below. | Pi capacity and 24/72-hour endurance NOT_RUN. |
| 016 | Release gates require paired native install and retained evidence, plus rechecking uploaded ZIPs. Check the final PR runs for artifacts. | UNSIGNED. |
| 017 | Architecture, operator handbooks, changelog and limitations. | Submit checksummed site reports. |

### Integration checks

The first native jobs exposed line wrapping in the machine-readable CRSF build identity. A raw-text formatter now preserves the JSON and has a regression test. The ArduCopter browser job found a replay test selector that matched both a selector and a numeric input. The test now targets the combobox role.

### 30-second Linux AMD64 parallel PTY trial

[Raw metrics](../benchmarks/phase-08-1/parallel-pty-linux-amd64.json). Two concurrent processes, GNSS 115200 and CRSF 420000, synthetic wire frames. Hash-equivalent original byte counts and no queue drops. CPU is process CPU divided by wall duration and memory is child peak RSS. WAL and input queue peaks are sampled. Latency samples use oldest read in each sync and commit batch.

| Metric | GNSS | CRSF |
| --- | ---: | ---: |
| Preserved raw bytes | 345,515 | 1,260,000 |
| Indexed frames | 7,274 | 63,000 |
| SQLite bytes after seal | 5,451,776 | 40,329,216 |
| Peak sampled WAL bytes | 4,210,672 | 4,503,192 |
| Time index bytes | 128,832 | 1,049,568 |
| Peak RSS KiB | 20,288 | 23,808 |
| Process CPU seconds | 0.887 | 3.414 |
| Process filesystem write bytes | 16,691,200 | 96,489,472 |
| Read→sync P50 / P95 / P99 / max ms | 446 / 456 / 461 / 463 | 244 / 254 / 291 / 359 |
| Read→commit P50 / P95 / P99 / max ms | 663 / 878 / 909 / 911 | 266 / 494 / 514 / 538 |

The initial CRSF projection used 181,088,256 SQLite bytes at the same synthetic frame count. Moving session constants out of individual rows reduced it to 40,329,216. The measured combined footprint still grows quickly. Scaling this forcing workload linearly gives about 140 GB in 24 hours and 420 GB in 72 hours, before reserved space and operational margin. These are planning estimates, not Pi measurements or minimum device capacities. Measure actual growth in Level 3 before Level 5, configure a free-space floor, and use a suitably sized storage device. On both Pi models the serial line ceiling is the same for the same configured baud. Media type, delivered frame rate, board load and filesystem affect measured growth and latency.

The first paired report used editable sources with an older 0.8.0 installation metadata label. A separate [installed 0.8.1 wheel run](../benchmarks/phase-08-1/parallel-pty-installed-wheel-amd64.json) preserved the same byte and frame counts. Maximum read-to-commit was 565.62 ms for CRSF and 1075.09 ms for GNSS. GNSS missed the one-second target in this repeat. Report software correctness and latency separately. Future sustained runs should profile scheduler delays and SQLite checkpoints with the real frame mix.

The second native build passed installed self-tests and exposed a packaging-test side effect. The migration harness ran the candidate's helper with bytecode enabled and added unlisted files to the verified bundle. The harness now disables bytecode creation and re-verifies both bundles after migration.
