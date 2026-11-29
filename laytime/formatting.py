"""Human-readable formatting helpers shared by the UI and CSV export."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .models import days


def format_duration(td: timedelta) -> str:
    """Days / hours / minutes, e.g. ``3d 12h 05m`` (rounded to the minute)."""
    total_minutes = int((Decimal(td.total_seconds()) / 60).quantize(Decimal(1), ROUND_HALF_UP))
    sign = "-" if total_minutes < 0 else ""
    total_minutes = abs(total_minutes)
    d, rem = divmod(total_minutes, 1440)
    h, m = divmod(rem, 60)
    return f"{sign}{d}d {h:02d}h {m:02d}m"


def format_days(td: timedelta, places: int = 6) -> str:
    """Decimal days, e.g. ``3.500000``."""
    return f"{days(td).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):f}"


def format_hours(td: timedelta, places: int = 2) -> str:
    return f"{(days(td) * 24).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):f}"


def format_money(amount: Decimal, currency: str = "USD") -> str:
    return f"{currency} {Decimal(amount):,.2f}"


def format_dt(dt: datetime | None) -> str:
    return "" if dt is None else dt.strftime("%a %d %b %Y %H:%M")
