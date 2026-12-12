# Historical time and clock evidence

The wire types live in packages/protocol/src/ofn_protocol/time_evidence.py. A timestamp, a diagnostic about a clock and a mapping between clocks are three distinct records. Raw data stays immutable.

| Basis | Meaning and limitations |
|---|---|
| utc, unix, center_receive | UTC-labelled Unix seconds, Unix clock or time of arrival at the center. Arrival does not identify capture time. |
| gps | Continuous seconds since 1980-01-06. A map needs a verified GPS minus UTC offset for the specific interval. A GPS week and millisecond field alone leave era and leap handling unresolved. |
| utc_time_of_day | NMEA receiver clock. RMC retains DDMMYY without imposing a century. Neither the host date nor the file date supplies a missing day. |
| flight_boot, monotonic | Elapsed seconds scoped to the observed boot. Cross-boot offsets cannot be reused. |
| presentation, simulation | Video playhead or virtual time. Preserve the original recording and timeline. |
| receiver_utc_unverified, unknown | A receiver-reported timeline or a source ordinal. Unknown rows have no duration and are browsed manually. |

The NMEA projection adds 86,400 nominal seconds on a transition from 23:xx to 00:xx, marks MIDNIGHT and splits other backward steps into another epoch. This heuristic cannot distinguish every restart or missing day. A reported 23:59:60 is a separate untimed event. Do not extend an anchor across a possible leap, restart, discontinuity or ambiguous date. No automatic leap table is assumed. In flight logs, regressions in boot milliseconds or sample time and transitions into or out of missing time split the affected topic. SYSTEM_TIME can retain both time_boot_ms and time_unix_usec. Unset Unix zero is excluded. Topic fields are evidence, not a generated UTC mapping.

## Diagnostics

ClockEvidence retains device, clock, boot UUID, time source and method, measurement time, state, timestamp resolution, optional offset, uncertainty, root delay, dispersion, frequency, last synchronization and validity duration. Unknown is null or absent. REPORTED_SYNC is the service's claim. Resolution is the OS-reported step and carries no accuracy guarantee. Chrony System time uses local minus reference seconds. PTP master_offset is reported in seconds from the tool's nanoseconds. The adapter does not establish a relationship between a PTP hardware clock and the system clock. Chrony tracking may use NTP, local or external references. Keep separate reviewed reference records before assigning a specific source.

Runtime Diagnostics exposes clock_evidence through its existing isolated probe. OFN_CLOCK_DIAGNOSTIC selects local, system, chrony or ptp. Default local only reads OS information. The recorder samples the selected diagnostic at most once per minute, with a two-second subprocess timeout. No command changes the time service. A missing utility or failed query gives UNAVAILABLE. Ground Review → Clock Quality shows retained measurements for each selected session.

## Mapping contract

Ground anchors contain raw t, offset-aware utc, uncertainty_s, source and optional boot_session. A point anchor covers only t. A positive radius_s requires drift_ppm. A candidate must match the boot and lie within the interval. The GPS check compares epoch + t − gps_utc_s with the supplied UTC within the stated uncertainty. Ambiguous, unknown or out-of-scope mappings remain UNSYNCHRONIZED. For elapsed clocks a missing boot prevents mapping.

For one valid anchor the UTC estimate is the anchor UTC plus elapsed source seconds. The error bound is anchor uncertainty plus absolute elapsed seconds times drift_ppm divided by one million. Above time_limit_s (default 1 s) the result is LOW_CONFIDENCE with the bound and no UTC. Only supply evidence for which a drift bound is defensible. Manually declared zero is an explicit claim and should never stand in for an unknown measurement.

Flight Review's existing source-to-reference anchors are separate. They require source/target identity and basis, provenance, radius and uncertainty. Ground master timelines reject manual log and video links above their threshold. The operator must include both clock errors in a manual link. No automatic joint fit, nearest-time join, clock correction, or inference from the shared experiment UUID occurs. The historical exporter keeps the clock records and declared anchors for audit.
