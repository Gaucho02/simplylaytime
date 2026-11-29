"""The laytime calculation.

Method
------
For each port the period from NOR tendered (or the first SOF entry, if
earlier) to completion is cut into segments at every boundary that can change
the answer: SOF period start/end, excepted calendar windows, laytime
commencement and the exact moment laytime expires. Each segment is then
classified once:

1. Before laytime commencement nothing counts, except time actually worked
   when "unless sooner commenced" applies.
2. Once on demurrage (and "once on demurrage, always on demurrage" applies)
   everything counts, except event types listed in
   ``terms.excepted_on_demurrage`` (default: vessel breakdown).
3. Otherwise an excepted SOF type (weather, shifting, ...) does not count,
   an excepted calendar period (Sunday, holiday, ...) does not count unless
   "unless used" applies and cargo was being worked, and everything else
   counts - laytime is running clock time, gaps in the SOF included.

Consecutive segments with identical treatment are merged for readability.

Reversible laytime pools the allowance across ports and carries laytime used
forward; non-reversible laytime settles each port on its own.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Optional, Sequence

from .calendar import ExceptedCalendar, Interval
from .models import (
    EVENT_PRIORITY,
    CommencementRule,
    EventType,
    LaytimeError,
    LaytimeTerms,
    PortCall,
    PortResult,
    SOFEvent,
    Settlement,
    TimeSheetRow,
    VoyageResult,
)

ZERO = timedelta(0)


def calculate(ports: Sequence[PortCall], terms: LaytimeTerms) -> VoyageResult:
    """Run the laytime calculation for one or more port calls."""
    if not ports:
        raise LaytimeError("At least one port call is required.")

    dem = terms.demurrage_rate
    des = terms.effective_despatch_rate
    results: list[PortResult] = []

    if terms.reversible:
        total_allowed = sum((p.allowed.as_timedelta() for p in ports), ZERO)
        used_so_far = ZERO
        for p in ports:
            r = _calculate_port(p, terms, allowed_total=total_allowed, used_before=used_so_far)
            used_so_far += r.used
            results.append(r)
        s = Settlement(total_allowed, used_so_far, dem, des)
        return VoyageResult(
            terms=terms,
            ports=results,
            allowed=total_allowed,
            used=used_so_far,
            time_saved=s.time_saved,
            time_lost=s.time_lost,
            demurrage=s.demurrage,
            despatch=s.despatch,
        )

    for p in ports:
        allowed = p.allowed.as_timedelta()
        r = _calculate_port(p, terms, allowed_total=allowed, used_before=ZERO)
        r.settlement = Settlement(allowed, r.used, dem, des)
        results.append(r)
    settlements = [r.settlement for r in results if r.settlement]
    return VoyageResult(
        terms=terms,
        ports=results,
        allowed=sum((s.allowed for s in settlements), ZERO),
        used=sum((s.used for s in settlements), ZERO),
        time_saved=sum((s.time_saved for s in settlements), ZERO),
        time_lost=sum((s.time_lost for s in settlements), ZERO),
        demurrage=sum((s.demurrage for s in settlements), start=Decimal(0)),
        despatch=sum((s.despatch for s in settlements), start=Decimal(0)),
    )


# ---------------------------------------------------------------------------
# Per-port calculation
# ---------------------------------------------------------------------------


def laytime_commencement(
    port: PortCall,
    terms: LaytimeTerms,
    calendar: Optional[ExceptedCalendar] = None,
    already_on_demurrage: bool = False,
) -> datetime:
    """When laytime starts to count at ``port``.

    If the vessel arrives already on demurrage (reversible laytime exhausted
    at an earlier port) there is no notice time: time counts from NOR.
    """
    nor = port.nor_tendered
    if already_on_demurrage or terms.commencement_rule is CommencementRule.ON_NOR:
        return nor
    if terms.commencement_rule is CommencementRule.TURN_TIME:
        return nor + terms.turn_time
    if terms.commencement_rule is CommencementRule.GENCON_NOON:
        if nor.time() <= time(12, 0):
            return datetime.combine(nor.date(), time(13, 0))
        candidate = datetime.combine(nor.date() + timedelta(days=1), time(6, 0))
        cal = calendar or _calendar_for(port, terms)
        for _ in range(14):  # skip Sundays / holidays / excepted days
            if not cal.contains(candidate):
                break
            candidate += timedelta(days=1)
        return candidate
    raise LaytimeError(f"Unsupported commencement rule {terms.commencement_rule}.")


def _calendar_for(port: PortCall, terms: LaytimeTerms) -> ExceptedCalendar:
    if not terms.except_holidays:
        return ExceptedCalendar(terms.excepted_windows)
    sof_holidays = [
        Interval(e.start, e.end, e.remark or "Holiday (per SOF)")
        for e in port.events
        if e.type is EventType.HOLIDAY
    ]
    return ExceptedCalendar(terms.excepted_windows, port.holidays, sof_holidays)


def _is_excepted(event: SOFEvent, terms: LaytimeTerms) -> bool:
    if event.counts is not None:
        return not event.counts
    if event.type is EventType.HOLIDAY:
        return False  # handled through the calendar
    return event.type in terms.excepted_types


def _governing_event(events: Sequence[SOFEvent], a: datetime, b: datetime, terms: LaytimeTerms) -> Optional[SOFEvent]:
    covering = [e for e in events if e.start <= a and e.end >= b]
    if not covering:
        return None
    return min(
        covering,
        key=lambda e: (0 if _is_excepted(e, terms) else 1, EVENT_PRIORITY.index(e.type)),
    )


def _classify(
    event: Optional[SOFEvent],
    cal: Optional[Interval],
    before_commencement: bool,
    on_demurrage: bool,
    terms: LaytimeTerms,
) -> tuple[bool, str]:
    """Return ``(counted, note)`` for one segment."""
    working = event is not None and event.type is EventType.WORKING

    if before_commencement:
        if not (working and terms.count_time_used_before_commencement):
            return False, "Before laytime commenced"
        # Time actually used counts, subject to the usual exceptions below.

    if on_demurrage and terms.once_on_demurrage:
        if event is not None and event.type in terms.excepted_on_demurrage:
            return False, f"Excepted even on demurrage ({event.type.label})"
        return True, "On demurrage"

    if event is not None and _is_excepted(event, terms):
        return False, "Excepted (per override)" if event.counts is False else "Excepted"
    if cal is not None:
        if terms.unless_used and working:
            return True, f"{cal.label} - time used counts"
        return False, f"Excepted: {cal.label}"
    note = "On demurrage" if on_demurrage else "Laytime"
    if before_commencement:
        note = "Time used before commencement counts"
    return True, note


def _calculate_port(
    port: PortCall,
    terms: LaytimeTerms,
    allowed_total: timedelta,
    used_before: timedelta,
) -> PortResult:
    completion = port.completion
    already_on_dem = used_before > ZERO and used_before >= allowed_total
    calendar = _calendar_for(port, terms)
    commence = laytime_commencement(port, terms, calendar, already_on_dem)

    sheet_start = min([port.nor_tendered, *(e.start for e in port.events)])
    if completion <= sheet_start:
        raise LaytimeError(f"{port.name}: completion must be after NOR tendered.")

    timed_events = [e for e in port.events if e.type is not EventType.HOLIDAY or not terms.except_holidays]
    intervals = calendar.intervals(sheet_start, completion)

    cuts = {sheet_start, completion}
    if sheet_start < commence < completion:
        cuts.add(commence)
    for e in timed_events:
        cuts.update(t for t in (e.start, e.end) if sheet_start < t < completion)
    for i in intervals:
        cuts.update(t for t in (i.start, i.end) if sheet_start < t < completion)
    points = sorted(cuts)

    running = used_before
    expired_at: Optional[datetime] = port.nor_tendered if already_on_dem else None
    rows: list[TimeSheetRow] = []

    for a, b in zip(points, points[1:]):
        event = _governing_event(timed_events, a, b, terms)
        cal = next((i for i in intervals if i.start <= a and i.end >= b), None)
        desc = event.type.label if event else "No SOF entry (time running)"
        remark = event.remark if event else ""
        if cal and not event:
            desc = cal.label

        seg_start = a
        while seg_start < b:
            on_dem = running >= allowed_total
            counted, note = _classify(event, cal, seg_start < commence, on_dem, terms)
            seg_end = b
            if counted and not on_dem and running + (b - seg_start) > allowed_total:
                seg_end = seg_start + (allowed_total - running)  # laytime expires here
            if counted:
                running += seg_end - seg_start
                if expired_at is None and running >= allowed_total and seg_end - seg_start > ZERO:
                    expired_at = seg_end
            rows.append(
                TimeSheetRow(
                    port=port.name,
                    start=seg_start,
                    end=seg_end,
                    description=desc,
                    event_type=event.type if event else None,
                    counted=counted,
                    on_demurrage=on_dem and counted,
                    note=note,
                    remark=remark,
                    running_total=running,
                )
            )
            seg_start = seg_end

    return PortResult(
        port=port,
        commencement=commence,
        completion=completion,
        allowed=allowed_total - used_before if terms.reversible else allowed_total,
        used=running - used_before,
        rows=_merge(rows),
        laytime_expired_at=expired_at,
    )


def _merge(rows: list[TimeSheetRow]) -> list[TimeSheetRow]:
    out: list[TimeSheetRow] = []
    for r in rows:
        if r.end <= r.start:
            continue
        prev = out[-1] if out else None
        if (
            prev is not None
            and prev.end == r.start
            and (prev.description, prev.event_type, prev.remark, prev.counted, prev.on_demurrage, prev.note)
            == (r.description, r.event_type, r.remark, r.counted, r.on_demurrage, r.note)
        ):
            prev.end = r.end
            prev.running_total = r.running_total
        else:
            out.append(r)
    return out
