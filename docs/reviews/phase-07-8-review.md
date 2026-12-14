# 0.7.8 edge maintenance candidate

[Audit](phase-07-8-audit.md) · [Lifecycle](../architecture/edge-update-lifecycle.md) · [Trust](../architecture/software-supply-chain.md) · [Measurements](../benchmarks/phase-07-8/README.md) · [Operator guide](../deployment/edge-update-client.zh-CN.md)

Local baseline 147 tests. Expanded suite 162 passed with one existing TestClient warning. The first older database fixture exposed missing stored_at and route support. An installer pip check also wrote to JSON stdout. Both were fixed. Retaining two trial installations together exhausted the backup reserve. Separate temporary directories resolved the issue without weakening free-space checks. Each trial rebuilds previous sources. Preserve actual candidate CI JSON and workflow URLs on the PR.

- U01–04, U18–21, U27 use the native historical transition test, receipt regression and build switch checks. Fault tests exercise lock contention, WAL snapshots, interruption recognition and prefix isolation.
- U05–12, U16–17 and U24–25 cover architecture and Python, tampering, an ephemeral Ed25519 test key, simulated interrupted reads, disk and protection checks, incompatible schema rejection and approval policy. No migration is attempted. Physical outage and power loss not tested.
- U13–15, U26 test an interrupted ledger and injected activation/health faults. Real service restarts and rollback of a live unit remain NOT_RUN.
- U22 covers bounded downloads. U23 uses a local Playwright history fixture. U28 checks candidate consistency. Actual signed GitHub publication is NOT_RUN.
- Next work includes supervised post-start service checks, broader deployment-specific guards, signed key rotation, interruption testing on disposable systems, resumable transfer, long-term history pagination and physical three-board acceptance.

No official release, real signing, hardware upgrade, control integration or live service change is implied.

## Distribution regression

Run 49212894156 passed both native jobs but failed candidate assembly. uv added a .gitignore file before hashing. By default the Actions artifact omitted it. Packages from this run are rejected. The wheel output now goes into scratch space. Only built wheels move into the package. The native job rejects hidden entries before upload. Candidate assembly rechecks both downloaded trees against the original manifests. Check legacy artifacts after download as well. Never bypass a failed checksum or rewrite a historical manifest.
