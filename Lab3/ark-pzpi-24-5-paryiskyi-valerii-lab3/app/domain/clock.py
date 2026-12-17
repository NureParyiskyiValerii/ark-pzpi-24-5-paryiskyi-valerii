"""Estimation of the cube clock offset from request/response timestamp samples (NTP method).

For one exchange the device notes ``t0`` (request sent, device clock) and ``t3`` (response
received, device clock); the server notes ``t1`` (request received) and ``t2`` (response sent).

    offset θ = ((t1 − t0) + (t2 − t3)) / 2     – how far the server clock is ahead of the device
    delay  δ = (t3 − t0) − (t2 − t1)           – network round trip without server processing

A sample with a smaller delay has a smaller error bound (|error| ≤ δ / 2), so the estimate
uses the best half of the samples by delay and takes the median of their offsets, which
is robust to outliers caused by a single slow request.
"""

from dataclasses import dataclass
from datetime import datetime
from statistics import median


@dataclass(frozen=True, slots=True)
class ClockSample:
    t0: datetime
    t1: datetime
    t2: datetime
    t3: datetime

    @property
    def offset_ms(self) -> float:
        return (((self.t1 - self.t0) + (self.t2 - self.t3)) / 2).total_seconds() * 1000

    @property
    def delay_ms(self) -> float:
        return ((self.t3 - self.t0) - (self.t2 - self.t1)).total_seconds() * 1000


@dataclass(frozen=True, slots=True)
class ClockEstimate:
    offset_ms: int
    delay_ms: int
    error_bound_ms: int
    samples_used: int


def estimate_offset(samples: list[ClockSample]) -> ClockEstimate:
    """Robust offset estimate: median offset among the lowest-delay half of valid samples."""
    valid = [s for s in samples if s.delay_ms >= 0]
    if not valid:
        raise ValueError("no sample with a non-negative round-trip delay")
    best = sorted(valid, key=lambda s: s.delay_ms)[: max(1, len(valid) // 2)]
    best_delay = best[0].delay_ms
    return ClockEstimate(
        offset_ms=round(median(s.offset_ms for s in best)),
        delay_ms=round(best_delay),
        error_bound_ms=round(best_delay / 2),
        samples_used=len(best),
    )
