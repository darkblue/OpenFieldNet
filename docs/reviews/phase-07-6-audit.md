# Phase 7.6 baseline audit

Fetched main f6234be (merges #19 after #18). No open PRs at audit. The baseline [cloud](https://github.com/darkblue/OpenFieldNet/actions/runs/48938274391), [edge](https://github.com/darkblue/OpenFieldNet/actions/runs/48938274319) and [SITL](https://github.com/darkblue/OpenFieldNet/actions/runs/48938274298) workflows succeeded. Local Python baseline passed 122 tests. Reviewed AGENTS, README, change and issue registers.

| Existing component | Finding and action |
|---|---|
| GroundRun, scripts/ground_import.py | GGA uses uuid4 on every conversion. Same bytes can be counted twice. BenchReport preserves node_session but changed setup can conflict. Add deterministic lineage and duplicate warnings. |
| Edge Journal, LinuxProvider and diagnostics | WAL/FULL, read-only serial and hardware discovery already exist. A separate experiment directory and sealed manifest are missing. Keep recorder opt-in, reuse components and avoid servicing live devices. |
| GNSS | GGA checksum and time-of-day validation exist. No date or rollover management. Preserve raw evidence and distinguish unsynchronized satellite observations from positions. |
| MAVLink log providers, ground_analysis | Existing log browser retains topic fields within parser quotas. Ground projection chooses one position topic and uses coordinate presence as validity. Preserve per-topic clocks, raw field references, sentinels and independent validity. |
| Flight Review | Manual anchors carry a radius and uncertainty. Missing evidence must not infer a shared UTC. Add explicit clock diagnostics without changing system configuration. |
| Ground archive | Immutable bytes, session primary key, time index, SHA-256 and range exports exist. 32 sessions, 8 MiB, 20k rows and one in-process export slot. Keep per-volume caps and bound total inventory separately. |
| Map and analysis | Flags and neighbors survive overview reduction. Fix and position validity share one color decision. Session statistics separate units but lack compatibility and repeated-source indicators. |
| Exports | Separate position and signal files, internal SHA-256 checks. Need derivative provenance, spreadsheet sanitation and bounded recorder verification. |

Implementation sequence: clock and lineage contracts, recorder and historical conversion, segmented storage and review, software trials. Acceptance requires repeatable re-import, no invented clock links, bounded archive work, private offline storage and separate physical outcomes. No action or live projection path is added.
