"""Bounded event log."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class Event:
    seq: int
    at: str
    sim_time: str
    source: str
    action: str
    payload: dict[str, Any] = field(default_factory=dict)
    result: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at,
            "sim_time": self.sim_time,
            "source": self.source,
            "action": self.action,
            "payload": self.payload,
            "result": self.result,
        }


class EventLog:
    def __init__(self, maxlen: int = 2000) -> None:
        self._events: deque[Event] = deque(maxlen=maxlen)
        self._seq = 0

    def add(
        self,
        source: str,
        action: str,
        payload: dict[str, Any] | None = None,
        result: str = "ok",
        sim_time: str = "",
    ) -> Event:
        self._seq += 1
        event = Event(
            seq=self._seq,
            at=datetime.now().astimezone().isoformat(),
            sim_time=sim_time,
            source=source,
            action=action,
            payload=payload or {},
            result=result,
        )
        self._events.append(event)
        return event

    def since(self, seq: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        items = [e.as_dict() for e in self._events if e.seq > seq]
        return items[-limit:]

    def clear(self) -> None:
        self._events.clear()
