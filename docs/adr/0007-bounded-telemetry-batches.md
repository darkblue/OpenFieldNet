# 0007 · Bounded telemetry writes

Use bounded, nonblocking MQTT admission and microbatch the existing center writer. Keep the operation receipt queue independent. Examine receipts between live telemetry batches and wake the worker on either queue. Cap retained pending telemetry at 512 packets. Process up to 32 arrivals per database transaction and do not hold a lightly loaded queue open for a timer.

Bulk insert telemetry event rows, project only rows that passed the existing uniqueness constraints, and record risk transitions within the same transaction. Process contiguous groups with unique device and message IDs. Repeated IDs begin another group so SQL still observes sequence, generation and risk evidence in arrival order. A batch error rolls back its writes and appears in per-frame counters. Station reception observations use independent bulk inserts.

Compare the same 100-identity MQTT/TLS fixture before and after, including queue drops, uniqueness, order, commit latency and recovery. Verify the production PostGIS path in CI. Queue size is a bounded burst allowance; sustained overload remains visible through counters.
