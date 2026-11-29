"""simplylaytime calculation engine.

Pure Python, no web framework imports. Typical use::

    from laytime import calculate, LaytimeTerms, PortCall, AllowedLaytime, SOFEvent

    terms = LaytimeTerms.preset("SHEX", demurrage_rate=Decimal("15000"))
    port = PortCall("Santos", nor_tendered=..., allowed=AllowedLaytime(hours=Decimal(72)),
                    events=(SOFEvent(start, end, EventType.WORKING),))
    result = calculate([port], terms)
"""

from .calendar import ExceptedCalendar
from .engine import calculate, laytime_commencement
from .export import result_to_csv
from .formatting import format_days, format_dt, format_duration, format_hours, format_money
from .models import (
    DEFAULT_EXCEPTED_ON_DEMURRAGE,
    DEFAULT_EXCEPTED_TYPES,
    EVENT_LABELS,
    TERMS_PRESETS,
    AllowedLaytime,
    CommencementRule,
    EventType,
    ExceptedWindow,
    LaytimeError,
    LaytimeTerms,
    PortCall,
    PortResult,
    Settlement,
    SOFEvent,
    TimeSheetRow,
    VoyageResult,
    days,
    money,
)

__all__ = [
    "AllowedLaytime", "CommencementRule", "DEFAULT_EXCEPTED_ON_DEMURRAGE", "DEFAULT_EXCEPTED_TYPES",
    "EVENT_LABELS", "EventType", "ExceptedCalendar", "ExceptedWindow", "LaytimeError", "LaytimeTerms",
    "PortCall", "PortResult", "SOFEvent", "Settlement", "TERMS_PRESETS", "TimeSheetRow", "VoyageResult",
    "calculate", "days", "format_days", "format_dt", "format_duration", "format_hours", "format_money",
    "laytime_commencement", "money", "result_to_csv",
]
