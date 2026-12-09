# 0003 · Authorized operations on virtual patrols

Stage 4 extends the six-source demo. Only the three synthetic aircraft accept operations. Keep the telemetry schema stable. Use separate simulation-only MQTT request, status, receipt and heartbeat topics with explicit identity ACLs. Operator grants come from server configuration. An operator token signs its own role-bound session; a viewer credential cannot mint an operator session.

First build the typed request contract and durable state machine, then connect the center audit journal and browser console. Preserve request IDs, actor, expiry and outcome. Dispatch a request once with QoS 0, retain=false, a live connection epoch and a short expiry. Never recover or retry dispatch from the journal. The simulator commits the operation result and patrol state together before acknowledging it. A missing receipt means unconfirmed. Recovery of receipts is independent of command execution.

Exercise isolated outbound telemetry loss, synthetic position jump, missing position and time discontinuity. A fault stops virtual motion; clearing it enters paused state. Loss of the center heartbeat also latches a safe state. No receiver consumes hardware topics, actuator values or route coordinates. Fresh installations continue the existing moving demo. Restarted patrols wait for explicit recovery.

Acceptance covers authorization, duplicate IDs, conflicting requests, session changes, stale commands, expiry, safe holds, separate path behavior, restart, and a real browser → MQTT → simulator → durable receipt round trip.
