"""Data model for the laytime engine.

Everything here is plain Python (dataclasses + enums). Times are naive
``datetime`` objects in **port local time**, durations are ``timedelta`` and
money is ``decimal.Decimal``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Optional


class LaytimeError(ValueError):
    """Raised when the inputs cannot produce a meaningful calculation."""


# ---------------------------------------------------------------------------
# SOF event types
# ---------------------------------------------------------------------------


class EventType(str, Enum):
    """Type of a statement-of-facts period.

    Whether a type counts as laytime is decided by :class:`LaytimeTerms`
    (``excepted_types`` / ``excepted_on_demurrage``), not by the type itself,
    so the same SOF can be re-run under different charter party wordings.
    """

    WORKING = "working"
    WAITING = "waiting"
    WEATHER = "weather"
    SHIFTING = "shifting"
    HOLIDAY = "holiday"
    BREAKDOWN = "breakdown"
    STRIKE = "strike"
    OTHER_EXCEPTED = "other_excepted"
    OTHER_COUNTED = "other_counted"

    @property
    def label(self) -> str:
        return EVENT_LABELS[self]


EVENT_LABELS: dict[EventType, str] = {
    EventType.WORKING: "Working (loading / discharging)",
    EventType.WAITING: "Waiting / idle (e.g. for berth)",
    EventType.WEATHER: "Bad weather / rain",
    EventType.SHIFTING: "Shifting",
    EventType.HOLIDAY: "Holiday / weekend (per SOF)",
    EventType.BREAKDOWN: "Breakdown (vessel / owners' account)",
    EventType.STRIKE: "Strike / stoppage",
    EventType.OTHER_EXCEPTED: "Other - excepted",
    EventType.OTHER_COUNTED: "Other - counts",
}

#: Types excepted from laytime unless the terms say otherwise.
#: HOLIDAY is deliberately absent: holidays are governed by
#: ``LaytimeTerms.except_holidays`` (i.e. by SHINC / SHEX / SSHEX).
DEFAULT_EXCEPTED_TYPES: frozenset[EventType] = frozenset(
    {
        EventType.WEATHER,
        EventType.SHIFTING,
        EventType.BREAKDOWN,
        EventType.STRIKE,
        EventType.OTHER_EXCEPTED,
    }
)

#: Types that remain excepted even once the vessel is on demurrage.
#: A breakdown of the vessel is the classic example: owners cannot earn
#: demurrage from their own fault.
DEFAULT_EXCEPTED_ON_DEMURRAGE: frozenset[EventType] = frozenset({EventType.BREAKDOWN})

#: When SOF periods overlap, the first type in this list wins (after any
#: excepted type has been preferred over a counting one).
EVENT_PRIORITY: tuple[EventType, ...] = (
    EventType.BREAKDOWN,
    EventType.WEATHER,
    EventType.STRIKE,
    EventType.SHIFTING,
    EventType.OTHER_EXCEPTED,
    EventType.OTHER_COUNTED,
    EventType.WAITING,
    EventType.WORKING,
    EventType.HOLIDAY,
)


@dataclass(frozen=True)
class SOFEvent:
    """One period from the statement of facts.

    ``counts`` optionally overrides the terms for this single period:
    ``True`` forces it to count as laytime, ``False`` forces it excepted.
    """

    start: datetime
    end: datetime
    type: EventType = EventType.WORKING
    remark: str = ""
    counts: Optional[bool] = None

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise LaytimeError(
                f"SOF period '{self.remark or self.type.label}' ends "
                f"({self.end:%Y-%m-%d %H:%M}) before it starts ({self.start:%Y-%m-%d %H:%M})."
            )


# ---------------------------------------------------------------------------
# Charter party terms
# ---------------------------------------------------------------------------


class CommencementRule(str, Enum):
    """How laytime commences after notice of readiness (NOR)."""

    #: NOR tendered + turn time (e.g. 6 hours), the usual tanker/dry rule.
    TURN_TIME = "turn_time"
    #: GENCON 94 cl. 6(c): NOR up to and including 12:00 -> 13:00 same day;
    #: NOR after 12:00 -> 06:00 next working day.
    GENCON_NOON = "gencon_noon"
    #: Laytime starts on NOR tendered (no notice time).
    ON_NOR = "on_nor"

    @property
    def label(self) -> str:
        return {
            CommencementRule.TURN_TIME: "NOR + turn time",
            CommencementRule.GENCON_NOON: "GENCON: 13:00 / 06:00 next working day",
            CommencementRule.ON_NOR: "On NOR tendered",
        }[self]


@dataclass(frozen=True)
class ExceptedWindow:
    """A weekly recurring excepted period, e.g. Saturday 12:00 to Monday 08:00.

    Weekdays follow Python's convention: Monday = 0 ... Sunday = 6. A window
    whose end is not after its start (same weekday and time) spans a full week.
    """

    start_day: int
    start_time: time
    end_day: int
    end_time: time
    label: str = "Weekend"

    def __post_init__(self) -> None:
        for d in (self.start_day, self.end_day):
            if not 0 <= d <= 6:
                raise LaytimeError("Weekdays must be 0 (Monday) to 6 (Sunday).")

    def span(self) -> timedelta:
        days = (self.end_day - self.start_day) % 7
        delta = timedelta(days=days) + (
            datetime.combine(date.min, self.end_time) - datetime.combine(date.min, self.start_time)
        )
        if delta <= timedelta(0):
            delta += timedelta(days=7)
        return delta


#: Preset excepted calendars. Keys are what brokers write in the CP.
TERMS_PRESETS: dict[str, tuple[ExceptedWindow, ...]] = {
    "SHINC": (),
    "SHEX": (ExceptedWindow(6, time(0, 0), 0, time(0, 0), "Sunday"),),
    "SSHEX": (ExceptedWindow(5, time(0, 0), 0, time(0, 0), "Saturday/Sunday"),),
}


@dataclass(frozen=True)
class LaytimeTerms:
    """The laytime / demurrage clauses of the charter party."""

    demurrage_rate: Decimal
    #: Despatch per day; ``None`` means the market default of half demurrage.
    despatch_rate: Optional[Decimal] = None
    currency: str = "USD"

    commencement_rule: CommencementRule = CommencementRule.TURN_TIME
    turn_time: timedelta = timedelta(hours=6)
    #: "Unless sooner commenced": time actually worked before laytime
    #: commences counts as laytime.
    count_time_used_before_commencement: bool = True

    #: Label of the calendar terms, e.g. "SHINC", "SHEX", "SSHEX", "Custom".
    terms_label: str = "SHINC"
    excepted_windows: tuple[ExceptedWindow, ...] = ()
    #: Whether holidays (port holiday dates and HOLIDAY SOF periods) are excepted.
    except_holidays: bool = False
    #: "Unless used": working performed during an excepted calendar period counts.
    #: Default ``False`` = excepted even if used.
    unless_used: bool = False

    excepted_types: frozenset[EventType] = DEFAULT_EXCEPTED_TYPES
    once_on_demurrage: bool = True
    excepted_on_demurrage: frozenset[EventType] = DEFAULT_EXCEPTED_ON_DEMURRAGE

    #: Reversible laytime: load and discharge allowances are pooled.
    reversible: bool = False

    @classmethod
    def preset(cls, name: str, demurrage_rate: Decimal, **kwargs) -> "LaytimeTerms":
        """Build terms from a calendar preset ("SHINC", "SHEX", "SSHEX")."""
        key = name.upper()
        if key not in TERMS_PRESETS:
            raise LaytimeError(f"Unknown terms preset '{name}'.")
        kwargs.setdefault("excepted_windows", TERMS_PRESETS[key])
        kwargs.setdefault("except_holidays", key != "SHINC")
        return cls(demurrage_rate=Decimal(demurrage_rate), terms_label=key, **kwargs)

    @property
    def effective_despatch_rate(self) -> Decimal:
        if self.despatch_rate is None:
            return (Decimal(self.demurrage_rate) / 2).quantize(Decimal("0.01"), ROUND_HALF_UP)
        return Decimal(self.despatch_rate)


# ---------------------------------------------------------------------------
# Port calls
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AllowedLaytime:
    """Laytime allowed at a port: either fixed hours or rate x quantity.

    ``rate_per_day`` is in cargo units per day (e.g. 10,000 mt/day), so the
    allowance is ``quantity / rate_per_day`` days.
    """

    hours: Optional[Decimal] = None
    rate_per_day: Optional[Decimal] = None
    quantity: Optional[Decimal] = None

    def __post_init__(self) -> None:
        if self.hours is None and (self.rate_per_day is None or self.quantity is None):
            raise LaytimeError("Allowed laytime needs either hours, or a rate and a quantity.")
        if self.hours is not None and Decimal(self.hours) < 0:
            raise LaytimeError("Allowed laytime cannot be negative.")
        if self.hours is None and Decimal(self.rate_per_day) <= 0:
            raise LaytimeError("Load/discharge rate must be greater than zero.")

    def as_timedelta(self) -> timedelta:
        """Allowance as a ``timedelta``, rounded to the nearest second."""
        if self.hours is not None:
            seconds = Decimal(self.hours) * 3600
        else:
            seconds = Decimal(self.quantity) / Decimal(self.rate_per_day) * 86400
        return timedelta(seconds=int(seconds.quantize(Decimal(1), ROUND_HALF_UP)))

    def describe(self) -> str:
        if self.hours is not None:
            return f"{Decimal(self.hours).normalize():f} hours"
        return (
            f"{Decimal(self.quantity).normalize():f} @ "
            f"{Decimal(self.rate_per_day).normalize():f}/day"
        )


@dataclass(frozen=True)
class PortCall:
    """One load or discharge port with its NOR and statement of facts."""

    name: str
    nor_tendered: datetime
    allowed: AllowedLaytime
    events: tuple[SOFEvent, ...] = ()
    operation: str = "load"  # "load" or "discharge"
    #: End of laytime (e.g. hoses off / documents on board). Defaults to the
    #: end of the last SOF period.
    completed_at: Optional[datetime] = None
    #: Public holidays at this port (whole calendar days).
    holidays: tuple[date, ...] = ()

    @property
    def completion(self) -> datetime:
        if self.completed_at is not None:
            return self.completed_at
        if not self.events:
            raise LaytimeError(f"{self.name}: enter a completion time or at least one SOF period.")
        return max(e.end for e in self.events)


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class TimeSheetRow:
    """One line of the time-sheet."""

    port: str
    start: datetime
    end: datetime
    description: str
    event_type: Optional[EventType]
    counted: bool
    on_demurrage: bool
    note: str
    remark: str = ""
    #: Laytime counted at the end of this row (cumulative over the voyage
    #: when laytime is reversible, otherwise per port).
    running_total: timedelta = timedelta(0)

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    @property
    def time_counted(self) -> timedelta:
        return self.duration if self.counted else timedelta(0)


@dataclass
class Settlement:
    """Laytime used vs allowed and the resulting money."""

    allowed: timedelta
    used: timedelta
    demurrage_rate: Decimal
    despatch_rate: Decimal

    @property
    def time_lost(self) -> timedelta:
        return max(self.used - self.allowed, timedelta(0))

    @property
    def time_saved(self) -> timedelta:
        return max(self.allowed - self.used, timedelta(0))

    @property
    def demurrage(self) -> Decimal:
        return money(days(self.time_lost) * self.demurrage_rate)

    @property
    def despatch(self) -> Decimal:
        return money(days(self.time_saved) * self.despatch_rate)

    @property
    def balance(self) -> Decimal:
        """Positive: charterers pay owners (demurrage). Negative: owners pay despatch."""
        return self.demurrage - self.despatch


@dataclass
class PortResult:
    port: PortCall
    commencement: datetime
    completion: datetime
    allowed: timedelta
    used: timedelta
    rows: list[TimeSheetRow] = field(default_factory=list)
    #: Moment laytime expired at this port, if it did.
    laytime_expired_at: Optional[datetime] = None
    #: Per-port settlement (non-reversible only).
    settlement: Optional[Settlement] = None


@dataclass
class VoyageResult:
    terms: LaytimeTerms
    ports: list[PortResult]
    allowed: timedelta
    used: timedelta
    time_saved: timedelta
    time_lost: timedelta
    demurrage: Decimal
    despatch: Decimal

    @property
    def balance(self) -> Decimal:
        """Net amount: positive = due to owners, negative = due to charterers."""
        return self.demurrage - self.despatch

    @property
    def payable_to(self) -> Optional[str]:
        if self.balance > 0:
            return "Owners"
        if self.balance < 0:
            return "Charterers"
        return None

    @property
    def rows(self) -> list[TimeSheetRow]:
        return [r for p in self.ports for r in p.rows]


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------

CENT = Decimal("0.01")


def days(td: timedelta) -> Decimal:
    """Exact decimal number of days in a ``timedelta``."""
    micros = (td.days * 86400 + td.seconds) * 1_000_000 + td.microseconds
    return Decimal(micros) / Decimal(86_400_000_000)


def money(amount: Decimal) -> Decimal:
    """Round to cents, half up (the usual commercial rounding)."""
    return Decimal(amount).quantize(CENT, ROUND_HALF_UP)
