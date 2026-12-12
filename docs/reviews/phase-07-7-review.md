# OpenFieldNet 7.7 · Integrated evidence and ground monitor

Software candidate for controlled bench evaluation. Physical acceptance remains NOT_RUN. No live flight connections, command forwarding or hardware changes. Existing 24/72 hour runs were not touched.

[Audit](phase-07-7-audit.md) · [Architecture decision](../adr/0022-passive-bench-monitor.md) · [Manifest](../architecture/experiment-manifest.md) · [Series](../architecture/continuous-history-review.md) · [三机手册](../deployment/phase-07-7-hardware-acceptance.zh-CN.md) · [摄像头](../deployment/phase-07-7-camera.zh-CN.md)

## Candidate

The native Linux [build 48976271893](https://github.com/darkblue/OpenFieldNet/actions/runs/48976271893) ran at cae04c68f4dd75a60d50c31326280fca19138ed2cd7c7642f5bb73a1c986c868, build ID gha-48976271893.1, stage 7.7, ofn-edge 0.1.0 and Python 3.12. Both runners exercised offline install, same-wheel replacement under another build ID, rollback, config validation, recorder and native container smoke. The guide inside each pi-* folder references this repository for the review report. Verify the artifact digest then the inner SHA256SUMS and release.json. The packages are UNSIGNED. The subsequent viewer and documentation changes are outside the package.

| GitHub Actions artifact | Outer ZIP SHA-256 |
|---|---|
| [ARM64](https://github.com/darkblue/OpenFieldNet/actions/runs/48976271893/artifacts/16617422449) | 1b7ffb6881463bdf31e604315f73907701da8f0782b25fc3dec3a34ff1e54083 |
| [AMD64](https://github.com/darkblue/OpenFieldNet/actions/runs/48976271893/artifacts/16618006020) | 8698363fa40a0e98e5296c282860b4ab02a019112a1da53964f57ec7cd259261 |

Artifact downloads require repository access and expire under GitHub retention. The local gh redirect returned 403. The GitHub connector retrieved both ZIPs. Digests above come from Actions and verification of the inner bundle ran on the native runners. Archive the originals and receipts privately.

## Execution evidence

- Baseline 136 pytest. Before the station pagination regression 143 passed, one FastAPI TestClient deprecation warning. Ruff and mypy passed. TypeScript and Vite build passed. Chromium flight and communication suite 12 passed in 36.3 s against an isolated FastAPI/SQLite server with mocked transport. File API and WHEP failure were injected. USB hardware was absent.
- The [first Cloud run](https://github.com/darkblue/OpenFieldNet/actions/runs/48974623234) timed out in the existing research workflow with eight of nine live checks passing. The exact blocking action was not identified. No timeout or assertion was relaxed. [Subsequent Cloud](https://github.com/darkblue/OpenFieldNet/actions/runs/48975728551) and [candidate Cloud](https://github.com/darkblue/OpenFieldNet/actions/runs/48976271906) passed including acceptance, ARM64 build and PostgreSQL reliability. [ArduCopter SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48976271916) passed. [Live media](https://github.com/darkblue/OpenFieldNet/actions/runs/48975728542) passed on both synthetic RTSP and SRT variants. Consult the PR checks for the final viewer revision.
- The first new browser fixture omitted schema_version and gap_s. Validation correctly rejected it. The corrected fixture passed with validation unchanged. Docker Compose config validated the manual-camera overlay with review. No physical source was present.
- [Measured workloads and commands](../benchmarks/phase-07-7/README.md) include 36k, 144k and 864k rows. The 24 h input took 114.98 s wall time. Two clients read across volume boundaries. No rows were missing in these inputs. External conditions remain unmeasured.

### Recovery and deployed proxy verification

The restored workspace matched PR #21 at dfd116d with no uncommitted files. The final short software capture had sealed 30 of 30 scheduled samples across three volumes, with zero missed slots and zero read errors. This exercise used the cloud Linux host and a browser file-handle fixture.

The [push](https://github.com/darkblue/OpenFieldNet/actions/runs/48976870893) and [PR](https://github.com/darkblue/OpenFieldNet/actions/runs/48976904899) runs at dfd116d failed the subtitle test after 11 other cases passed. The direct API test had bypassed Nginx. In production routing, Nginx returned 301 for the slashless recording catalogue and FastAPI redirected the slash form back with 307. The player still received individual file ranges, masking the missing catalogue.

An exact route now proxies the catalogue without modifying its path. The regression requires a direct authenticated 200 and a known recording ID. An unauthenticated request returned 401. The first isolated proxy harness could not serve its private frontend build (403), so the repeat used a fresh build with the same static-file readability as deployments/web.Dockerfile. The 12 existing tests then passed in 47.2 s behind Nginx. Timeouts were unchanged.

A fresh TypeScript and Vite build served through the same proxy passed all 13 Chromium cases in 44.9 s. The new upload case verifies original content and byte ranges, metadata digest, experiment manifest, missing segment and unsynchronized playback.

Both [push](https://github.com/darkblue/OpenFieldNet/actions/runs/48991413241) and [PR](https://github.com/darkblue/OpenFieldNet/actions/runs/48991416622) Cloud checks passed on e9511b6. The [station recovery check](https://github.com/darkblue/OpenFieldNet/actions/runs/48991413248) timed out on the first attempt and passed unchanged on retry. That run did not preserve enough information to identify the cause. A separate SQLite reproduction confirmed an older recovered observation persisted but was absent from the newest 100 receipts after 100 newer arrivals. The authenticated receipt page now accepts an inclusive observed_through cutoff. The test checks the outage window independently from the latest mobile session within the original timeout. Archive totals stay global, the recovery count covers the returned page only. The UTC sort key does not change the original timestamp in the payload. Existing SITL producers use UTC. Legacy external offset sort keys are not rewritten. The full local regression including this case passed 144 tests in 15.04 s.

## Acceptance scope

| ID | Software status | Evidence and remaining boundaries |
|---|---|---|
| R01–R04 | PASS | Slow probe, overrun, error and regular rotation tests. Separate acquisition counts and write errors. |
| R05 | PASS | Killed-process journal recovery, partial exit, altered segment digest, injected SQLite error and low-space refusal. Power loss on physical storage untested. |
| R06 | PASS | Capture and receipt projection, role and digest conflict, completeness and retained unknown clock uncertainty. |
| R07–R08 | PASS | Cross-volume seek, gap and missing-part detection, linked active part. One series uses one clock. |
| R09–R10 | PASS | Two indexed 30-minute synthetic clips, range and digest checks. Original bytes separate from viewer OSD, JSON metadata and bounded VTT. |
| R11–R12 | PASS | Clock model, boot and date boundaries, drift, GPS offsets, unknown and high uncertainty rejection. Physical multi-clock accuracy NOT_RUN. |
| R13–R14 | PASS | Weighted raw counts including zero, missing fields, duplicate content, version provenance and part exclusion in comparisons. |
| R15–R16 | PASS | Complete small series ZIP checksums and range, large selected metric export, input and output budgets. Large full ZIP under concurrent disk contention unverified. |
| R17 | PARTIAL | Preset tests and three-role loopback on AMD64. No three-board installation. |
| R18 | PASS | Software fixture import and rejection tests. Manual reports remain declarations. |
| R19–R20 | PASS | Both native runner packages, receipt and rollback. No hardware inference. |
| R21–R23 | NOT_RUN | No physical Pi, real LAN, USB camera, Xbox, GNSS/PPS, third-party Windows GUI or endurance originals. |
| R24 | PASS | Local Python and Chromium suites plus CI evidence above, confined to executed workflows. |

## Operator handoff

Use the runbooks for a new static session. The monitor observes advancing local files and separately authenticated media. Optional independent service status uses the edge_pi_bench JSONL tail. Failure to read a share, stale counts and last known values do not establish device health. WebRTC loopback requires a browser on a compatible host. Recheck real camera, file permission and OS combinations. Keep clock and manual test originals offline. Parquet, signed releases, direct wide-area media and unattended deployment remain out of scope. No software evidence is an aircraft reliability or radio coverage guarantee.
