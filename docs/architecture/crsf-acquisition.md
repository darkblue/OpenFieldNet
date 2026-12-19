# Passive CRSF acquisition · Phase 8.1

See [ADR 0024](../adr/0024-passive-crsf-acquisition.md) for source attribution and reuse decisions.

```mermaid
flowchart LR
  A[Linux tty receive] --> B[Bounded read queue]
  B --> C[Raw volume and timestamp index]
  C --> D[Bounded projection queue]
  D --> E[CRSF decoder and local SQLite]
  C --> F[Offline recovery and SHA256 checks]
  E --> G[Local export and browser history]
  C --> H[Validated summary snapshot]
  H --> I[Edge diagnostics]
```

The two workers share no recovery state with other services. Exclusive tty ownership uses advisory flock and verified device identity. A kernel process that ignores advisory locking requires operator coordination. CRSF and GNSS share Linux read timestamps and Boot ID. A raw index entry covers one successful read, with its byte offset, UTC wall time, monotonic time, size and generation. A frame timestamp describes the Linux read that made decoding possible. Host UTC steps are recorded and same-host alignment uses monotonic time and matching device identity. Timestamp uncertainty is unknown. No RF timing or loss estimate is derived from serial data.

`session.json` records the capture configuration digest and installed build. A sealed CRSF segment has `.crsf`, `.idx` and `.json` siblings. An interrupted segment may retain `.partial`. The raw byte stream includes unknown frames, CRC failures, prefixes and incomplete tails. Exact byte evidence and offset indexing permit reconstruction of the SQLite projection. Frame records share build identity from their session on export. Sequence numbers use original byte positions among captured bytes and can have gaps. Generation changes prevent joining decoder buffers across observed discontinuities. Keep all adjacent segments for frames spanning a rotation.

Frame 0x14 records each supplied field separately. RSSI fields retain the unsigned encoded magnitudes (units −dBm). SNR is signed dB; LQ is percent when in range, with the raw value retained. RF mode and TX power are opaque device enums. Antenna fields do not prove a physical antenna configuration. Frame 0x16 has 16 raw 11-bit channels. The UI assigns no function to any channel.

A 256-item input queue feeds raw writes. Projection begins after raw bytes and time indexes sync. The secondary queue, batch and decoder buffer are bounded. Filesystem, process and hardware buffers can lose data during pressure. Storage low-water state pauses reads and the recorder preserves already stored bytes. SQLite failures leave raw bytes available. The latency report is a windowed summary of up to 4,096 recent samples per phase. Disk estimates must include SQLite, WAL, volume metadata and indexes. At 420,000 baud, 8N1, the raw theoretical ceiling is 42,000 B/s or 3.63 GB/day. The decoder workload and index overhead depend on the frame mix. The CLI stores data locally and exports only on request. The browser reads at most 5,000 rows per page and caps plot samples. Raw channels stay out of Edge summary and MQTT.
