# Phase 8.1 review

## Baseline

Fetched latest refs and tags. Main and merged PR #27 resolve to 09e2f55. VERSION 0.8.0 and DEVELOPMENT_PHASE 8.0.1. Preview.2 is a published prerelease at audit time. The phase branch starts directly at main. Reviewed AGENTS, CODEX_PROMPT, README, changelog, limitations and the serial, recorder, clock, service, package and publishing code. GNSS has PTY and native build evidence. Physical board, driver, boot and power-cut evidence remains pending. Repository search found no CRSF decoder. All captures inherit passive hardware scope and opt-in services.

Baseline `make test` first encountered the sandbox read-only uv cache. With `UV_NO_SYNC=1 UV_CACHE_DIR=/workspace/scratch/uv81`, 289 passed in 21.83 s with one pre-existing Starlette deprecation warning.

## Architecture and implementation order

[ADR 0024](../adr/0024-passive-crsf-acquisition.md) records module boundaries, license provenance and the staged implementation. Serial acquisition and journal are shared. CRSF decoding, CLI, history view, instance directory and service are protocol-specific. Normal Edge reads only summary state. Release evidence links the installed CLI tests to the native manifest.
