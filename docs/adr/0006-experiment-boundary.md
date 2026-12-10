# 0006 · Deterministic world and experiment evidence

Reuse the Python simulator's kinematics and packet impairment engine. Experiment backends expose pose and sensor observations on a virtual clock. Only the experiment evaluator has access to labeled faults and world pose. The classifier accepts the established telemetry envelope and independent observations. Topic handlers and operational snapshots continue to use observation-only payloads.

Preserve the existing lab lifecycle and checkpoint. Add a separate bounded archive of completed and in-progress runs, keyed by experiment ID. Archive records contain parameters, software revision, environment, metric provenance and actual execution summaries. JSON and CSV use the same stored run. The optional Gazebo and Webots integrations can implement the backend protocol without changing the app entry points.

Packet timings in an experiment share a virtual clock. Live node capture/send timestamps are source evidence; without a synchronization bound, a cross-node difference is not a measured one-way delay. Broker acknowledgements and operation processing confirmations remain independent. Report unsupported measurements as null. Reproduce unchanged seeded outputs across pause, chunking and reset.
