"""Fixed-step simulated clock."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


@dataclass
class SimClock:
    """A deterministic simulated clock.

    The wall clock only decides how many fixed steps to run in continuous mode.
    The plant always sees the same fixed ``step_s`` increments.
    """

    start: datetime
    scale: float = 60.0
    paused: bool = False
    mode: str = "continuous"
    step_s: float = 1.0
    now: datetime = field(init=False)

    def __post_init__(self) -> None:
        self.now = self.start

    @classmethod
    def from_iso(cls, value: str, scale: float, paused: bool, step_s: float) -> "SimClock":
        return cls(
            start=datetime.fromisoformat(value),
            scale=scale,
            paused=paused,
            step_s=step_s,
        )

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)

    def reset(self) -> None:
        self.now = self.start

    def iso(self) -> str:
        return self.now.isoformat()

    def hour_of_day(self) -> float:
        return self.now.hour + self.now.minute / 60.0 + self.now.second / 3600.0

    def snapshot(self) -> dict[str, object]:
        return {
            "sim_time": self.iso(),
            "start": self.start.isoformat(),
            "scale": self.scale,
            "paused": self.paused,
            "mode": self.mode,
            "step_s": self.step_s,
        }


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
