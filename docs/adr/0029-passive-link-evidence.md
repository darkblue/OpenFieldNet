# ADR 0029: Passive link evidence

Reuse the existing versioned Edge history envelope, acknowledged MQTT archive and authenticated observer read endpoint. Add a schema-1 `link_health` payload inside the existing `observation` kind so older centers can still archive and acknowledge it with a bounded set of independent channels. There is no schema migration. A current snapshot is a projection of the latest source timestamp no later than the server clock. The projection rechecks freshness on reads. The timestamp basis explicitly identifies unverified source UTC.

A serial frame, local carrier, interface addressing, service reachability, MQTT session and media availability each answer a different question. Leave shared fault domains unknown without independent topology evidence. Allow only structured fields in link reports. This contract has no command route and uses no simulation authorization state to infer real flight-controller state.
