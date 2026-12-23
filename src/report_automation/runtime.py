"""Judges whether a job's runtime matches its usual runtime from past runs."""

from dataclasses import dataclass
from statistics import median

MIN_RUNS = 3
TOLERANCE = 0.25  # relative band around the median
MIN_TOLERANCE_SECONDS = 120  # short jobs jitter by minutes, so never go tighter than this


@dataclass
class UsualRuntime:
    typical_seconds: float | None
    low_seconds: float | None
    high_seconds: float | None
    consistent: bool
    runs: int

    def verdict(self, duration_seconds):
        """'normal' / 'slower' / 'faster' for a completed run, or None when it can't be judged."""
        if duration_seconds is None or not self.consistent:
            return None
        band = max(self.typical_seconds * TOLERANCE, MIN_TOLERANCE_SECONDS)
        if duration_seconds > self.typical_seconds + band:
            return "slower"
        if duration_seconds < self.typical_seconds - band:
            return "faster"
        return "normal"


def analyze(durations):
    if len(durations) < MIN_RUNS:
        return UsualRuntime(None, None, None, False, len(durations))
    typical = median(durations)
    band = max(typical * TOLERANCE, MIN_TOLERANCE_SECONDS)
    consistent = all(abs(d - typical) <= band for d in durations)
    return UsualRuntime(typical, min(durations), max(durations), consistent, len(durations))


def format_duration(seconds):
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"
