"""Turn the HTML form into engine inputs, and back.

The form is captured as a plain, JSON-serialisable *state* dict so it can be
re-rendered (after errors or via "Edit inputs") and re-posted for CSV export
without any server-side storage.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from laytime import (
    DEFAULT_EXCEPTED_ON_DEMURRAGE,
    DEFAULT_EXCEPTED_TYPES,
    TERMS_PRESETS,
    AllowedLaytime,
    CommencementRule,
    EventType,
    ExceptedWindow,
    LaytimeError,
    LaytimeTerms,
    PortCall,
    SOFEvent,
)

PRESETS = ["SHINC", "SHEX", "SSHEX", "CUSTOM"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# Types the user can toggle as excepted (holidays follow the SHINC/SHEX choice).
TOGGLEABLE_TYPES = [t for t in EventType if t not in (EventType.WORKING, EventType.HOLIDAY)]


def empty_port(operation: str = "load") -> dict[str, Any]:
    return {
        "name": "", "operation": operation, "nor": "", "completed": "",
        "allowed_mode": "hours", "allowed_hours": "", "rate": "", "quantity": "",
        "holidays": "", "events": [{"start": "", "end": "", "type": "working", "remark": ""}],
    }


def default_state() -> dict[str, Any]:
    return {
        "reference": "", "currency": "USD", "demurrage_rate": "", "despatch_rate": "",
        "terms_preset": "SHINC",
        "custom_start_day": "5", "custom_start_time": "12:00",
        "custom_end_day": "0", "custom_end_time": "08:00",
        "unless_used": False, "once_on_demurrage": True, "reversible": False,
        "commencement_rule": CommencementRule.TURN_TIME.value, "turn_time_hours": "6",
        "count_before_commencement": True,
        "excepted_types": sorted(t.value for t in DEFAULT_EXCEPTED_TYPES),
        "breakdown_excepted_on_demurrage": EventType.BREAKDOWN in DEFAULT_EXCEPTED_ON_DEMURRAGE,
        "ports": [empty_port("load")],
    }


def example_state() -> dict[str, Any]:
    """A realistic SHEX load-port example to show the tool working."""
    s = default_state()
    s.update(reference="MV Example Star / 55,000 mt wheat / CP 10 Feb 2026", demurrage_rate="18000",
             terms_preset="SHEX")
    s["ports"] = [{
        "name": "Rosario", "operation": "load", "nor": "2026-03-05T09:30", "completed": "2026-03-10T16:00",
        "allowed_mode": "rate", "allowed_hours": "", "rate": "16000", "quantity": "55000", "holidays": "",
        "events": [
            {"start": "2026-03-05T09:30", "end": "2026-03-05T20:00", "type": "waiting", "remark": "Waiting for berth"},
            {"start": "2026-03-05T20:00", "end": "2026-03-05T23:00", "type": "shifting", "remark": "Shifting anchorage to berth"},
            {"start": "2026-03-05T23:00", "end": "2026-03-07T04:00", "type": "working", "remark": "Loading"},
            {"start": "2026-03-07T04:00", "end": "2026-03-07T10:00", "type": "weather", "remark": "Rain, hatches closed"},
            {"start": "2026-03-07T10:00", "end": "2026-03-10T14:00", "type": "working", "remark": "Loading"},
            {"start": "2026-03-10T14:00", "end": "2026-03-10T16:00", "type": "other_counted", "remark": "Draft survey / docs"},
        ],
    }]
    return s


# ---------------------------------------------------------------------------
# Form -> state
# ---------------------------------------------------------------------------


def state_from_form(form) -> dict[str, Any]:
    """Read a Werkzeug ``MultiDict`` into a state dict (no validation)."""
    g = lambda k, d="": (form.get(k) or d).strip()  # noqa: E731
    s = default_state()
    for k in ("reference", "currency", "demurrage_rate", "despatch_rate", "terms_preset",
              "custom_start_day", "custom_start_time", "custom_end_day", "custom_end_time",
              "commencement_rule", "turn_time_hours"):
        s[k] = g(k, s[k] if k in ("currency", "terms_preset", "commencement_rule") else "")
    for k in ("unless_used", "once_on_demurrage", "reversible", "count_before_commencement",
              "breakdown_excepted_on_demurrage"):
        s[k] = form.get(k) == "on"
    s["excepted_types"] = form.getlist("excepted_types")

    indices = sorted({int(m.group(1)) for k in form.keys() if (m := re.fullmatch(r"port-(\d+)-name", k))})
    ports = []
    for i in indices:
        p = lambda k: (form.get(f"port-{i}-{k}") or "").strip()  # noqa: E731
        starts, ends = form.getlist(f"port-{i}-ev_start"), form.getlist(f"port-{i}-ev_end")
        types, remarks = form.getlist(f"port-{i}-ev_type"), form.getlist(f"port-{i}-ev_remark")
        events = [
            {"start": a.strip(), "end": b.strip(), "type": t, "remark": r.strip()}
            for a, b, t, r in zip(starts, ends, types, remarks)
            if a.strip() or b.strip() or r.strip()
        ]
        ports.append({
            "name": p("name"), "operation": p("operation") or "load", "nor": p("nor"),
            "completed": p("completed"), "allowed_mode": p("allowed_mode") or "hours",
            "allowed_hours": p("allowed_hours"), "rate": p("rate"), "quantity": p("quantity"),
            "holidays": p("holidays"), "events": events,
        })
    s["ports"] = ports or [empty_port()]
    return s


# ---------------------------------------------------------------------------
# State -> engine inputs
# ---------------------------------------------------------------------------


class FormErrors(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _dec(value: str, label: str, errors: list[str], required: bool = True, minimum: Decimal | None = Decimal(0)):
    if not value:
        if required:
            errors.append(f"{label} is required.")
        return None
    try:
        d = Decimal(value.replace(",", ""))
    except InvalidOperation:
        errors.append(f"{label}: '{value}' is not a number.")
        return None
    if not d.is_finite() or (minimum is not None and d < minimum):
        errors.append(f"{label} must be {minimum} or more.")
        return None
    return d


def _dt(value: str, label: str, errors: list[str], required: bool = True) -> datetime | None:
    if not value:
        if required:
            errors.append(f"{label} is required.")
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        errors.append(f"{label}: '{value}' is not a valid date/time (use YYYY-MM-DD HH:MM).")
        return None


def _time(value: str, label: str, errors: list[str]) -> time | None:
    try:
        return time.fromisoformat(value)
    except ValueError:
        errors.append(f"{label}: '{value}' is not a valid time.")
        return None


def build_inputs(state: dict[str, Any]) -> tuple[list[PortCall], LaytimeTerms]:
    """Validate the state and build engine objects; raises :class:`FormErrors`."""
    errors: list[str] = []
    dem = _dec(state.get("demurrage_rate", ""), "Demurrage rate", errors)
    des = _dec(state.get("despatch_rate", ""), "Despatch rate", errors, required=False)
    turn = _dec(state.get("turn_time_hours", ""), "Turn time", errors, required=False) or Decimal(0)

    preset = (state.get("terms_preset") or "SHINC").upper()
    if preset == "CUSTOM":
        st = _time(state.get("custom_start_time", ""), "Excepted period start", errors)
        et = _time(state.get("custom_end_time", ""), "Excepted period end", errors)
        try:
            sd, ed = int(state.get("custom_start_day", 5)), int(state.get("custom_end_day", 0))
        except ValueError:
            sd, ed = 5, 0
        windows = ()
        if st and et:
            label = f"{WEEKDAYS[sd][:3]} {st:%H:%M} - {WEEKDAYS[ed][:3]} {et:%H:%M}"
            windows = (ExceptedWindow(sd, st, ed, et, label),)
    elif preset in TERMS_PRESETS:
        windows = TERMS_PRESETS[preset]
    else:
        errors.append(f"Unknown terms '{preset}'.")
        windows = ()

    try:
        rule = CommencementRule(state.get("commencement_rule") or "turn_time")
    except ValueError:
        errors.append("Unknown laytime commencement rule.")
        rule = CommencementRule.TURN_TIME

    excepted = frozenset(EventType(v) for v in state.get("excepted_types", []) if v in EventType._value2member_map_)
    on_dem = frozenset({EventType.BREAKDOWN}) if state.get("breakdown_excepted_on_demurrage") else frozenset()

    ports: list[PortCall] = []
    for n, p in enumerate(state.get("ports", []), start=1):
        name = p.get("name") or f"Port {n}"
        nor = _dt(p.get("nor", ""), f"{name}: NOR tendered", errors)
        completed = _dt(p.get("completed", ""), f"{name}: completion", errors, required=False)
        if p.get("allowed_mode") == "rate":
            rate = _dec(p.get("rate", ""), f"{name}: rate per day", errors)
            qty = _dec(p.get("quantity", ""), f"{name}: cargo quantity", errors)
            if rate is not None and rate == 0:
                errors.append(f"{name}: rate per day must be greater than zero.")
                rate = None
            allowed = AllowedLaytime(rate_per_day=rate, quantity=qty) if rate and qty is not None else None
        else:
            hrs = _dec(p.get("allowed_hours", ""), f"{name}: allowed laytime (hours)", errors)
            allowed = AllowedLaytime(hours=hrs) if hrs is not None else None

        holidays: list[date] = []
        for h in filter(None, (x.strip() for x in re.split(r"[,\s;]+", p.get("holidays", "")))):
            try:
                holidays.append(date.fromisoformat(h))
            except ValueError:
                errors.append(f"{name}: holiday '{h}' is not a date (YYYY-MM-DD).")

        events: list[SOFEvent] = []
        for k, e in enumerate(p.get("events", []), start=1):
            s = _dt(e.get("start", ""), f"{name} SOF row {k}: from", errors)
            t = _dt(e.get("end", ""), f"{name} SOF row {k}: to", errors)
            try:
                et = EventType(e.get("type") or "working")
            except ValueError:
                errors.append(f"{name} SOF row {k}: unknown event type.")
                continue
            if s and t:
                try:
                    events.append(SOFEvent(s, t, et, e.get("remark", "")))
                except LaytimeError as exc:
                    errors.append(f"{name} SOF row {k}: {exc}")

        if nor and allowed:
            if completed is None and not events:
                errors.append(f"{name}: enter a completion time or at least one SOF row.")
                continue
            ports.append(PortCall(name=name, nor_tendered=nor, allowed=allowed, events=tuple(events),
                                  operation=p.get("operation", "load"), completed_at=completed,
                                  holidays=tuple(holidays)))
    if not state.get("ports"):
        errors.append("Add at least one port.")
    if errors:
        raise FormErrors(errors)

    terms = LaytimeTerms(
        demurrage_rate=dem,
        despatch_rate=des,
        currency=(state.get("currency") or "USD").upper()[:5],
        commencement_rule=rule,
        turn_time=timedelta(hours=float(turn)),
        count_time_used_before_commencement=bool(state.get("count_before_commencement")),
        terms_label=preset.title() if preset == "CUSTOM" else preset,
        excepted_windows=windows,
        except_holidays=preset != "SHINC",
        unless_used=bool(state.get("unless_used")),
        excepted_types=excepted,
        once_on_demurrage=bool(state.get("once_on_demurrage")),
        excepted_on_demurrage=on_dem,
        reversible=bool(state.get("reversible")),
    )
    return ports, terms
