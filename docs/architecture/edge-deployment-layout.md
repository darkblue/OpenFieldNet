# Edge deployment layout · Phase 7.8.2

Decision — use one stable per-user namespace. The release parser accepts 0.M.P, so VERSION is 0.8.0 and manifest stage is 8.0. Phase 7.8.2 denotes the engineering task. Hardware identities stay in TOML.

| Binding | Default under HOME | lab-a example |
| --- | --- | --- |
| XDG_DATA_HOME | .local/share/openfieldnet-edge | openfieldnet-edge-lab-a |
| XDG_CONFIG_HOME | .config/openfieldnet/edge.toml | openfieldnet/edge-lab-a.toml |
| XDG_STATE_HOME | .local/state/openfieldnet-edge | openfieldnet-edge-lab-a |
| User unit below XDG_CONFIG_HOME/systemd/user | ofn-edge.service | ofn-edge-lab-a.service |
| Launcher below ~/.local/bin | ofn-edge | ofn-edge-lab-a |

Absolute XDG roots override the first four defaults. Explicit paths are recorded in maintenance/layout.json. Keep the same environment on each login. A launcher points through current. Per-prefix flock coordinates updates, service changes and bench collection. A durable Level 4 marker survives interruption. Installed release directories keep the complete approved native bundle to reproduce manifest and wheel checks independently. Budget an extra extracted single-architecture bundle per retained release, plus the virtual environment and snapshots. No other architecture or full workspace is required. Keep current and previous intact.

Normalization uses a private XDG data journal and serializes source and target changes. The plan binds the candidate, source, occupied destination, configs, trust policy and database bytes. Rechecking and nonblocking locks reduce races. Stop unmanaged writers first. The SQLite online backup API and integrity and row checks precede handover. Original sibling archives are evidence. Rebuild environments at the final path. Do not run archived shebangs. Quiescent operation and operator review are mandatory because independent filesystem renames cannot be a single power-fail atomic transaction.

Service observations preserve the manager state independently of binding, launch identity, writes, diagnostic freshness and restart count. Local masking needs explicit unit approval. The dashboard consumes the existing reviewed JSON schema. Reasons and archive hashes stay in the local result sidecar.
