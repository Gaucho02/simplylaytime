"""Excepted calendar periods (weekends under SHEX/SSHEX, holidays)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

from .models import ExceptedWindow


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    label: str


class ExceptedCalendar:
    """Expands weekly windows and holiday dates into concrete intervals."""

    def __init__(
        self,
        windows: Iterable[ExceptedWindow] = (),
        holidays: Iterable[date] = (),
        extra: Iterable[Interval] = (),
    ) -> None:
        self.windows = tuple(windows)
        self.holidays = tuple(sorted(set(holidays)))
        self.extra = tuple(extra)

    def intervals(self, start: datetime, end: datetime) -> list[Interval]:
        """All excepted intervals overlapping ``[start, end)``, sorted by start."""
        out: list[Interval] = []
        for w in self.windows:
            span = w.span()
            # Look back far enough to catch a window that began before `start`.
            d = start.date() - timedelta(days=8)
            while d <= end.date():
                if d.weekday() == w.start_day:
                    s = datetime.combine(d, w.start_time)
                    e = s + span
                    if s < end and e > start:
                        out.append(Interval(s, e, w.label))
                d += timedelta(days=1)
        for h in self.holidays:
            s = datetime.combine(h, time(0, 0))
            e = s + timedelta(days=1)
            if s < end and e > start:
                out.append(Interval(s, e, f"Holiday {h:%d %b}"))
        out.extend(i for i in self.extra if i.start < end and i.end > start)
        return sorted(out, key=lambda i: (i.start, i.end))

    def covering(self, start: datetime, end: datetime) -> Interval | None:
        """The interval that fully covers ``[start, end)``, if any."""
        for i in self.intervals(start, end):
            if i.start <= start and i.end >= end:
                return i
        return None

    def contains(self, moment: datetime) -> bool:
        return any(i.start <= moment < i.end for i in self.intervals(moment, moment + timedelta(seconds=1)))
