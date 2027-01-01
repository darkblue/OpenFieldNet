# Phase 8.6 candidate review

Baseline: `2f86d859819a7bf5332616b4486600a393e26645f00a3f981c00dda809b95154`. See the [baseline](phase-08-6-baseline.md) and [record contract](../adr/0029-passive-link-evidence.md).

| Scope | Evidence or limitation |
| --- | --- |
| SAFE-01–03 | Existing operation namespace and ACL unchanged. The isolated simulator regression exercises lease expiry, rejection of old epochs and explicit recovery from a pause. |
| LINK-01–03 | Local interface, IP, HTTPS, MQTT, media and collector evidence are separate. Tests cover missing observations, expiry and out-of-order archive delivery. Optional ModemManager status and signal reads use existing permissions. Physical radio tests were not run. |
| OBS-01–02 | Source timestamps are unverified at the center. HTTPS request timing is measured on one host. Passive flight-controller heartbeat and raw modes are separate. EKF evidence and verified firmware-specific RTL or LAND interpretation remain unavailable. |
| PERF-01–02 | [Queue-pressure output](../benchmarks/phase-08-6/queue-pressure.json) from the existing 4096-event synthetic test. Run `uv run --locked --all-packages python scripts/benchmark_phase85_queue.py` to reproduce. No end-to-end hardware performance claim. |
| UI-01 | Browser test follows the read-only current and archived evidence. No combined Flight Review timeline was added. |
| SEC-01 | Existing TLS, retention and authorization contracts are preserved. Production certificate revocation remains blocked. |
| RELEASE-01 | Candidate packages use the existing dual-architecture workflow. Public distribution is separate from the candidate build. |
| HW-01 | NOT_RUN for Pi, modem, real outages, power loss, radio and endurance. |

Limits: no physically verified modem measurements, no inferred fault-domain independence, and no causal correlation between sources. The history view aligns the individual statuses by report timestamp for inspection. It does not assert a common physical clock. No new control action or device-writing endpoint was added. See the [read-only operator guide](../deployment/phase-08-6-link-safety.zh-CN.md).

Early GitHub native run [53135510389](https://github.com/darkblue/OpenFieldNet/actions/runs/53135510389) exposed a core wheel dependency regression. Typed evidence validation was moved to Center ingress. A wheel installed with the existing standalone installer on Linux AMD64 subsequently started with no extra runtime dependencies and returned UNKNOWN for an unobserved cellular interface. Both native architectures are checked again on the corrected commit.
