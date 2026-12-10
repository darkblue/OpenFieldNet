"""Label-aware evaluation around a label-blind navigation detector."""

from collections import Counter
from datetime import timedelta

from ofn_protocol.integrity import assess

from .quality import percentiles
from .world import EPOCH, Fault


class NavigationEvaluation:
    def __init__(self):
        self.sample: dict | None = None
        self.previous: dict | None = None
        self.counts: Counter[str] = Counter()
        self.events: list[dict] = []
        self.last_state = None
        self.episode: float | None = None
        self.detected = False
        self.delays: list[float] = []
        self.positive_episodes = 0

    def observe(self, packet: dict, at: float) -> None:
        if self.sample is None or packet["sequence"] > self.sample["sequence"]:
            self.previous = self.sample
            self.sample = packet | {"received_at": (EPOCH + timedelta(seconds=at)).isoformat()}

    def score(
        self, at: float, labels: set[Fault], station_evidence: list[dict] | None = None
    ) -> None:
        if at < 1:
            return
        assessment: dict
        if self.sample is None:
            assessment = {
                "state": "UNKNOWN",
                "findings": [
                    {
                        "category": "communication",
                        "code": "telemetry_unavailable",
                        "state": "UNKNOWN",
                    }
                ],
                "evidence": {},
            }
        else:
            assessment = assess(
                self.sample, self.previous, EPOCH + timedelta(seconds=at), True, station_evidence
            )
        flagged = any(f["code"] != "comparison_missing" for f in assessment["findings"])
        actual = bool(labels)
        self.counts[("tp" if flagged else "fn") if actual else ("fp" if flagged else "tn")] += 1
        if actual and self.episode is None:
            self.episode = at
            self.detected = False
            self.positive_episodes += 1
        elif not actual:
            self.episode = None
        if self.episode is not None and flagged and not self.detected:
            self.delays.append(round(at - self.episode, 4))
            self.detected = True
        current = (assessment["state"], tuple(f["code"] for f in assessment["findings"]))
        if current != self.last_state and len(self.events) < 64:
            self.events.append({"at_s": at, "expected_anomaly": actual, "assessment": assessment})
        self.last_state = current

    def report(self) -> dict:
        tp, fp, tn, fn = (self.counts[x] for x in ("tp", "fp", "tn", "fn"))
        return {
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "false_alarm_rate": fp / (fp + tn) if fp + tn else None,
            "positive_episodes": self.positive_episodes,
            "detected_episodes": len(self.delays),
            "detection_delay_s": percentiles(self.delays),
            "events": self.events,
        }
