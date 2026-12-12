# Bounded historical evidence in Review

Ground Evidence Recorder is an opt-in Linux CLI, independent of the runtime service. It reuses the existing LinuxProvider, Journal and clock diagnostic. No broker, database server or video runtime is needed to acquire local evidence. The recorder has no live publish or control interface.

~~~text
device directory (experiment, device, recording session, boot)
  → SQLite WAL + read-only serial bytes + optional authorized attachments
  → sealed manifest and original-file ZIP for private retention
  → recorder / nmea / jsonl conversion and per-part index
  → authenticated Ground Review → separate topic, epoch and volume
  → bounded sample queries, review, statistics and selected export
existing authorized flight logs → existing Log Review → topic projection
~~~

## Source custody

One device and acquisition session per private directory. Creation, attachments, recording, sealing and packaging refuse overwrites. The acquisition lock excludes concurrent writers except explicit notes. The running marker distinguishes interrupted capture. Check the SQLite ledger before sealing, retain incomplete directories and keep the original acquisition machine and files available for independent review. A clean shutdown or a valid ZIP digest says nothing about sensor accuracy or sample completeness.

Sealing hashes the exported event stream, identity document and allowlisted originals. The working database and lock files stay local. New ZIPs are stored without compression and verified without extraction. The reader bounds archive and directory size, names, count, manifest size and hashes. Reject arbitrary third-party archives. SHA-256 detects mismatches against a known digest, not malicious replacement of both manifest and files. Originals, including annotations and video, require access controls and manual privacy review.

## Derivations

A sorted configuration digest, raw SHA-256, converter version, topic and clock epoch identify a series. A UUID derived from the series and part number identifies a volume. The source experiment, original device session where available, and attachment hashes remain distinct from the display session. The default existing flight projection preserves the original log session ID for compatibility. The offline LAN command derives a stable session while keeping the original acquisition identity. An explicit new conversion setting creates a separate derivative. Preserve the setup document alongside the index.

Ground storage uses BEGIN IMMEDIATE for digest, identity and quota checks plus insertion of metadata, immutable input bytes and ordered samples. Identical bytes for the same session return the stored result. Changed bytes for that session conflict. A matching derived identity under another session reuses a record only when its observations agree. Separate test conditions and conversions remain separate in comparisons. Previously imported v1 records remain readable. Their original bytes and IDs are never rewritten or silently coalesced. The derived index covers new insertions, so review repeated-source warnings for older inputs.

The importer reads bounded rows, hashes the source before and after conversion, and writes index.json last. An interrupted batch can leave completed immutable parts. Check the index before uploading. The CLI retains a line audit of NMEA duplicates, unsupported and invalid data. Only consecutive identical timed sentences within a topic are suppressed as measurements. Untimed rows have order only. GSA DOP and GSV counts are carried once per sentence. GSV signal IDs and constellations have separate streams. Unknown bands cannot establish compatibility. Retain original statements to interpret manufacturer-specific fields.

## Capacity and access

| Boundary | Current limit |
|---|---|
| Recorder | 300,000 journal events, ≤290,000 planned samples, ≤72 h per run, 2 GiB package plus working space |
| Converter | 512 MiB source, 16 KiB setup, up to 32 streams, 5,000 rows or about 5 MiB per buffer by default, 256 volumes per conversion |
| Review | 256 sessions and 512 MiB of raw uploads in total, 8 MiB and 20,000 observations per document, admission reserve of 64 MiB plus four times the next upload |
| Queries and exports | 500 ordered samples per page, six sessions per comparison, one active export per API process, one volume per export |
| Flight logs | Original separate 16-log, 8 MiB and 20,000 point limits. ULog sampling still applies before projection. |

The index on series and time finds overlapping volumes. Query each by session, time range and ordinal page. Curves and paths stop at gaps. Crossing volumes never creates a synthetic segment. Do not sum percentages, count separate versions as independent runs or assume a missing upload succeeded. Derived ZIPs contain source-index.json, clock-evidence.json and export metadata. The original recorder ZIP is a separate artifact. CSV cells starting with spreadsheet formula characters are quoted as text. Position exports remain independent from signal diagnostics.

Monitor free disk separately from raw quota. Reserve room for SQLite indexes, journals and temporary export buffers. Back up consistently. There is no automatic eviction. See the [1 h and 4 h measurements](../benchmarks/phase-07-6/README.md) and [time evidence contract](time-evidence.md).
