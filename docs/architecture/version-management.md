# 0.8.0 · Phase 8.0.1

VERSION determines wheel versions and technical stage 8.0. DEVELOPMENT_PHASE identifies the integration milestone. Preview tags identify a publication of an existing native build. They never change its bytes. Neither string changes database or wire schemas.

New schema 3 bundles include both files. edge_install checks internal wheel metadata, GNSS modules, console entry point and companion files to derive feature_manifest. INCLUDED records packaged capability. The paired native trial binds installed tests to release.json SHA-256, platform, commit and run.attempt. The publisher independently checks both. A missing phase or feature in older receipts means UNKNOWN. The launch receipt and the disk receipt may diverge. Service status uses a fresh same-boot writer snapshot with the manager PID and unit to identify a running build.

# 0.7.9 · Phase 7.8.1

The technical stage field stays 7.9, derived from VERSION. Phase 7.8.1 names the maintenance task. Schema and wire versions are unchanged. Dashboard reads release and installed versions from manifests and receipts.

# Edge 0.7.8

Use the [maintenance lifecycle](edge-update-lifecycle.md) and [publisher policy](software-supply-chain.md). The earlier receipt format below remains compatible.

# Edge build identity · Phase 7.7

At 6b5d97a Edge, Protocol, Transport and MAVLink all identified as 0.1.0. Schema 2 recorded commit, stage, build ID and file hashes. Installed distribution checks and isolated activation already existed. The stage allowlist, CI upgrade fixture and wheel version were maintained independently. A process could outlive a change of current.

## Release contract

VERSION is authoritative for the four edge wheel distributions. For this pre-1.0 line 0.M.P maps to project stage M.P. Update their project.version fields with VERSION and run uv lock. Native builds run uv lock --check, build each workspace package, verify internal distribution names and versions in the actual wheel metadata and reject drift before issuing a schema 3 candidate. Unrelated applications, configuration versions, evidence schemas, SQL migrations and wire protocols retain their own versions. CLI --version returns the installed distribution version. It cannot identify an installation by itself.

release.json includes release_version, package_version, legacy version, stage, full git_commit, build_id, UTC build_timestamp, ci_run_id and ci_run_attempt (null for local builds), architecture, Python target and builder, feature presets, lock SHA-256 and files. SHA256SUMS covers files plus the manifest to avoid self-reference. The native artifact name includes release, platform, SHA and run.attempt. Each rerun may have a different digest. Compare the trusted Actions record and outer ZIP digest separately. No release is promoted automatically. All packages are UNSIGNED. OIDC attestation would require a reviewed protected tag workflow, id-token and attestations write permissions, a supported repository plan and a verifier pinned to this repository and workflow. GitHub Releases would additionally require authorized publication. The Preview workflow supports approved prereleases. Attestations remain unavailable.

## Installation and observation

The installation directory key hashes the manifest digest and feature preset. New installations retain release.json beside openfieldnet-build.json with wheel and manifest hashes, dependencies, path, install time and validation result. No original archive is required by status --json. The receipt binds the inner candidate, not the outer ZIP assembled after installation tests. Schema 1 is readable without invented receipts. Schema 2 and old 0.1.0 receipts retain their original fields. Unknown metadata stays unknown. Installed distribution checks are version checks, not cryptographic checks of every installed file.

compare validates the candidate before comparing the current receipt. NOT_INSTALLED, UNKNOWN, INCOMPATIBLE, INTEGRITY_FAILURE, SAME_BUILD and DIFFERENT_BUILD do not imply chronology. No SHA ordering. A new bundle may have the same distribution version as a different build. Selecting another preset changes installation identity even for the same candidate.

The running process pins its resolved environment and receipt at module startup. It reads current separately on observation. RESTART_REQUIRED describes a difference at observation time. UNKNOWN applies to legacy processes without evidence. CLI --build-info reports only its own process. The authenticated runtime /v1/inventory and recorder status.json inventory record the configuration digest, paths and timestamps. The recorder digest covers sampling options. An installation timestamp represents initial creation of that isolated release. Rollback reactivates it. No process management is performed.

Export each device snapshot separately. The Hardware Acceptance Center accepts the inventory object under the operator-selected experiment and matching device role. It retains an allowlisted historical projection, excludes local paths, preserves the source hash and recomputes mismatches. The operator supplies the association, not a time synchronization assertion. Use one immutable experiment per boot/build interval. Keep raw captures, receipts, LAN and endurance originals, inventory, USB/GNSS, video and clock evidence together offline. For manual board reports add the installed receipt's package object and verify the running inventory. Legacy missing identity cannot certify a new build. Historical media and third-party logs inherit no build automatically. Follow their source digest and experiment manifest. Compare locally before and after the run. The LAN collector retains a build reference per role. A shared experiment UUID alone never proves identical software or clocks.

## Regression map

B01–03 and B06–07 use tests/integration/test_edge_release.py and native wheel checks. B04–05, B08–09 and B11 use scripts/edge_release_check.py with two real installations, an existing process and a detached source directory. B10 covers an old-format fixture. B12 checks conflicting evidence. B13 uses Chromium in apps/dashboard/tests/flight.live.ts. B14 uses the native and cloud workflows. No board or long-running service is required for these checks.
