# ADR 0024 · Passive CRSF acquisition
Status — accepted for Phase 8.1

Reuse the GNSS Linux read-only serial owner, bounded reader handoff and wire journal through an explicit journal format. GNSS keeps its filenames, JSON representation and defaults. CRSF uses its own database, raw suffix, input configuration, parser and systemd unit. Both record their host read clocks. The durable wire stream is the source of truth and the SQLite projection is replaceable. Keep a common installation maintenance lock and per-port `flock` across the two processes.

The resolver will accept only configured terminal paths and the shared serial identity checks. On Linux x86_64 and ARM64, termios2 sets and reads back custom host rates. Failure is explicit. Driver readback and PTY evidence do not establish physical line timing. Input to both parsers is scheduled independently of history UI. Export to bounded local JSON windows, with same-boot monotonic alignment and explicit uncertainty. Services stay disabled until the operator enables them.

Implement in order — decoder and format adapter, offline command and tests, service and maintenance integration, read-only history, deployment and release gates. Require parser fixtures, byte preservation, duplicate recovery, serial exclusivity, SQLite and capacity failure evidence, both native installs after kit removal and post-upload digest checks. Physical receivers, drivers, boot, power loss and prolonged recordings need board evidence.

Wire facts reference [TBS CRSF V3 a73f7dc](https://github.com/tbs-fpv/tbs-crsf-spec/blob/a73f7dc5386e5b8744aa4a23b3af5354ee0d4c92/crsf.md), CC BY-SA 4.0 specification. Decoder and fixtures are original implementations, without copying the specification's code or any GPL-3.0 ExpressLRS source.
