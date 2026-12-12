# 0020 · Separate historical ground sessions in Review

Accepted for Phase 7.5 extension.

Existing Flight Review supports a playback clock but a single continuous polyline cannot represent position loss. Use an additive indexed SQLite archive in the optional review volume, reuse the existing parsers and playback controls and carry segment IDs through rendering and export. Keep scalar diagnostics in independent tables. Never infer a common clock, common signal unit or verified position from shared experiment membership.

This retains the original live database, LAN ledger and edge service boundaries. The cost is duplicate indexed storage and recomputation of derived statistics. Limit imports, comparison fan-out and export concurrency. Preserve the proposed larger analytical store as a separate capacity decision.
