# Phase 03 scenario fixtures

The scenario files configure a shared virtual clock. scripts/run_phase_03_scenarios.py runs each fixture and performs the following checks.

| ID | Expected behavior and acceptance |
|---|---|
| S01 | Unique packets equal offers. Evaluated normal movement and ordinary deterministic error produce zero false alerts. |
| S02 | Measured virtual P95 and jitter are positive. |
| S03 | Duplicate and out-of-order rates are both positive. |
| S04 | One stream misses messages and recovers while the other delivers all of its messages. |
| S05 | All configured uplinks miss messages and later deliver again. Real center and broker restarts run as separate Compose tests. |
| S06 | Two distinct station identities retain their own raw observations of the same device. |
| S07 | Degraded receiver and accuracy evidence produces DEGRADED and at least one detection. |
| S08 | Time-aligned independent station evidence produces an observable conflict. |
| S09 | The real alignment function reports MISALIGNED for a two-second offset. |
| S10 | The terrain evaluator reports UNKNOWN when safe clearance cannot be established across NoData. |
| S11 | The terrain evaluator reports CONFLICT on the low candidate route. |
| S12 | Packet duplicates and at least three navigation evidence categories occur in a single trial. |
