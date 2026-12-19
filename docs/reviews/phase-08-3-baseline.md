# Phase 8.3 baseline

The starting main commit is `7e8dfcba38959f7ddcc538352f49bf344533ee811175ca610f619b5e2ef5b0d9`, the merge of PR #29. Main's [native run](https://github.com/darkblue/OpenFieldNet/actions/runs/50499365908) and [cloud run](https://github.com/darkblue/OpenFieldNet/actions/runs/50499365835) passed. The repository's latest public preview at audit was 0.8.0-preview.2.

The three recorders already share read-only device ownership, raw segments, a separate timestamp index, a derived SQLite projection and an explicit recovery path. The raw hot path writes twice per read and both sync and commit are capped at 450 ms internally. A configured history cap stops acquisition. `auto_delete=true` is rejected and `retention_days` does not reclaim files. Snapshots are refreshed at raw sync cadence. Nightly hardware and power-cut evidence do not exist.

EdgeArchive persists allowlisted samples, independently of sealed raw custody. Telemetry Observation reads individual bounded JSON pages and local SHA-verified raw segments. Series Review assembles compatible explicitly timed parts; Flight Review also retains the existing flight-log providers. These paths preserve clock provenance and are reused. Native packages already use per-service stable systemd names, explicit approval, XDG bindings and a Linger check at activation. Templates share one example tty and node and therefore require deliberate provisioning for multiple receivers and boards.

The development plan starts with batched durability and guarded whole-session eviction. It adds an immutable archive format and authenticated catalogue/review/export, then layers provisioning and independent center retention on the existing native trial. Physical boot, device hotplug, endurance and power-cut qualification remain separate.

The first local baseline ended with 306 passed and two storage-gate failures. Both installer cases reached their 384 MiB reserve check with 199 MiB free. Main CI independently passed. The previous run's disposable test installation was removed after benchmarking, while keeping the wire samples and reports.
