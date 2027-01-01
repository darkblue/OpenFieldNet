# Phase 8.6 baseline

The verified remote main was `2f86d859819a7bf5332616b4486600a393e26645f00a3f981c00dda809b95154`. No open PR was listed. Public Preview `v0.8.5-preview.1` was already available. Linux AMD64 baseline `make test-fast PYTEST_ARGS=-q` passed 352 tests with 17 paced tests deselected.

Edge already has single-flight hardware, HTTPS and media probes, protocol journals, and a confirmed history path. Center keeps Edge history separate from live state and simulated operations. Existing leases, authentication and replay controls remain the control boundary. Phase 8.6 adds independent evidence with conservative states, a bounded read projection and UI, and keeps physical modem/radio and power-loss validation separate.
