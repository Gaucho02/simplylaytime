"""Worked laytime examples, each checked by hand in the comments.

Calendar reference (2026): Mon 2 Mar, Thu 5 Mar, Fri 6 Mar, Sat 7 Mar,
Sun 8 Mar, Mon 9 Mar; Tue 7 Apr; Mon 4 May; Mon 1 Jun, Wed 10 Jun.
"""

from datetime import date, datetime as dt, time, timedelta
from decimal import Decimal as D

import pytest

from laytime import (
    AllowedLaytime,
    CommencementRule,
    EventType,
    ExceptedWindow,
    LaytimeError,
    LaytimeTerms,
    PortCall,
    SOFEvent,
    calculate,
    format_duration,
    result_to_csv,
)

H = lambda n: timedelta(hours=n)  # noqa: E731


def work(start, end, remark=""):
    return SOFEvent(start, end, EventType.WORKING, remark)


def port(nor, events, hours=None, rate=None, qty=None, name="Port", op="load", **kw):
    allowed = AllowedLaytime(hours=D(hours)) if hours is not None else AllowedLaytime(rate_per_day=D(rate), quantity=D(qty))
    return PortCall(name=name, nor_tendered=nor, allowed=allowed, events=tuple(events), operation=op, **kw)


# ---------------------------------------------------------------------------
# 1. Simple SHINC demurrage
# ---------------------------------------------------------------------------


def test_simple_shinc_demurrage():
    # Allowed 72h (3 days), demurrage USD 20,000/day, SHINC, 6h turn time.
    # NOR Mon 02 Mar 08:00 + 6h  -> laytime commences Mon 14:00.
    # Working Mon 14:00 -> Fri 06 Mar 02:00 = 3d 12h = 84h.
    # 84h used - 72h allowed = 12h lost = 0.5 day x 20,000 = USD 10,000.00.
    # Laytime expires Mon 14:00 + 72h = Thu 05 Mar 14:00.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("20000"))
    p = port(dt(2026, 3, 2, 8), [work(dt(2026, 3, 2, 14), dt(2026, 3, 6, 2))], hours=72)
    r = calculate([p], terms)

    assert r.ports[0].commencement == dt(2026, 3, 2, 14)
    assert r.used == H(84)
    assert r.time_lost == H(12)
    assert r.demurrage == D("10000.00")
    assert r.despatch == D("0.00")
    assert r.balance == D("10000.00") and r.payable_to == "Owners"
    assert r.ports[0].laytime_expired_at == dt(2026, 3, 5, 14)

    # Time-sheet: turn time (not counted), laytime, demurrage.
    rows = r.rows
    assert [(x.counted, x.on_demurrage) for x in rows] == [(False, False), (True, False), (True, True)]
    assert rows[0].duration == H(6)
    assert rows[1].end == dt(2026, 3, 5, 14) and rows[1].running_total == H(72)
    assert rows[2].running_total == H(84)


# ---------------------------------------------------------------------------
# 2. SHEX with a weekend
# ---------------------------------------------------------------------------


def test_shex_weekend_excepted():
    # SHEX = Sunday 00:00 - Monday 00:00 excepted. Allowed 48h, dem 15,000/day.
    # NOR Fri 06 Mar 10:00 + 6h -> commences Fri 16:00.
    # Counts Fri 16:00 -> Sun 00:00 = 32h (running 32h).
    # Sunday 08 Mar 00:00 -> Mon 00:00 excepted (24h).
    # Mon 00:00 + 16h -> laytime expires Mon 09 Mar 16:00 (running 48h).
    # Completed Tue 10 Mar 04:00 -> 12h on demurrage.
    # Used 60h, lost 12h = 0.5 day x 15,000 = USD 7,500.00.
    terms = LaytimeTerms.preset("SHEX", demurrage_rate=D("15000"))
    p = port(dt(2026, 3, 6, 10), [work(dt(2026, 3, 6, 16), dt(2026, 3, 10, 4))], hours=48)
    r = calculate([p], terms)

    assert r.used == H(60)
    assert r.ports[0].laytime_expired_at == dt(2026, 3, 9, 16)
    assert r.demurrage == D("7500.00")
    sunday = [x for x in r.rows if not x.counted and x.start == dt(2026, 3, 8)]
    assert len(sunday) == 1 and sunday[0].duration == H(24) and "Sunday" in sunday[0].note


def test_shex_custom_window_and_unless_used():
    # Custom "Saturday 12:00 to Monday 08:00" window, 'unless used'.
    # Allowed 100h (no demurrage reached). NOR Fri 06 Mar 06:00, turn time 0.
    # Work Fri 06:00 -> Sat 18:00 (36h clock), stop, work again Mon 09 Mar 08:00 -> 12:00.
    # Window Sat 12:00 -> Mon 08:00. Unless used: Sat 12:00-18:00 worked -> counts.
    # Sat 18:00 -> Mon 08:00 (38h) idle in window -> excepted.
    # Used = 36h + 4h = 40h; saved 60h = 2.5 days x 5,000 despatch = 12,500.00.
    window = ExceptedWindow(5, time(12), 0, time(8), "Sat 12:00 - Mon 08:00")
    terms = LaytimeTerms(demurrage_rate=D("10000"), excepted_windows=(window,), terms_label="Custom",
                         except_holidays=True, unless_used=True, turn_time=H(0))
    events = [work(dt(2026, 3, 6, 6), dt(2026, 3, 7, 18)), work(dt(2026, 3, 9, 8), dt(2026, 3, 9, 12))]
    r = calculate([port(dt(2026, 3, 6, 6), events, hours=100)], terms)
    assert r.used == H(40)
    assert r.despatch == D("12500.00")

    # Same SOF without 'unless used': Sat 12:00-18:00 is excepted too -> 34h used.
    terms_eiu = LaytimeTerms(demurrage_rate=D("10000"), excepted_windows=(window,), except_holidays=True, turn_time=H(0))
    assert calculate([port(dt(2026, 3, 6, 6), events, hours=100)], terms_eiu).used == H(34)


# ---------------------------------------------------------------------------
# 3. Weather interruption
# ---------------------------------------------------------------------------


def test_weather_interruption():
    # SHINC, allowed 36h, dem 10,000/day. NOR Tue 07 Apr 06:00 + 6h -> Tue 12:00.
    # Working Tue 12:00 -> Wed 08:00 (20h, running 20h)
    # Rain    Wed 08:00 -> Wed 14:00 (6h, excepted)
    # Working Wed 14:00 -> Thu 10:00 (20h): running hits 36h at Thu 06:00, then 4h demurrage.
    # Clock 46h - 6h weather = 40h used, 4h lost = 4/24 x 10,000 = 1,666.666.. -> 1,666.67.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"))
    events = [
        work(dt(2026, 4, 7, 12), dt(2026, 4, 8, 8)),
        SOFEvent(dt(2026, 4, 8, 8), dt(2026, 4, 8, 14), EventType.WEATHER, "Rain, hatches closed"),
        work(dt(2026, 4, 8, 14), dt(2026, 4, 9, 10)),
    ]
    r = calculate([port(dt(2026, 4, 7, 6), events, hours=36)], terms)
    assert r.used == H(40)
    assert r.time_lost == H(4)
    assert r.demurrage == D("1666.67")
    rain = [x for x in r.rows if x.event_type is EventType.WEATHER]
    assert len(rain) == 1 and not rain[0].counted and rain[0].remark == "Rain, hatches closed"


def test_weather_overlapping_working_wins():
    # SOF records "working" for the whole day but rain 10:00-12:00 inside it.
    # Excepted type beats counting type: 24h clock - 2h = 22h used.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), commencement_rule=CommencementRule.ON_NOR)
    events = [work(dt(2026, 4, 7, 0), dt(2026, 4, 8, 0)),
              SOFEvent(dt(2026, 4, 7, 10), dt(2026, 4, 7, 12), EventType.WEATHER)]
    r = calculate([port(dt(2026, 4, 7, 0), events, hours=48)], terms)
    assert r.used == H(22)


# ---------------------------------------------------------------------------
# 4. Despatch
# ---------------------------------------------------------------------------


def test_despatch_rate_times_quantity():
    # 50,000 mt @ 10,000 mt/day = 5 days = 120h allowed. Dem 12,000 -> despatch 6,000 (half).
    # NOR Mon 04 May 08:00, 12h turn time -> Mon 20:00. Completed Thu 07 May 20:00 = 72h used.
    # Saved 48h = 2 days x 6,000 = USD 12,000.00 due to charterers.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("12000"), turn_time=H(12))
    p = port(dt(2026, 5, 4, 8), [work(dt(2026, 5, 4, 20), dt(2026, 5, 7, 20))], rate=10000, qty=50000)
    r = calculate([p], terms)
    assert r.allowed == H(120)
    assert terms.effective_despatch_rate == D("6000.00")
    assert r.time_saved == H(48)
    assert r.despatch == D("12000.00")
    assert r.demurrage == D("0.00")
    assert r.balance == D("-12000.00") and r.payable_to == "Charterers"


def test_explicit_despatch_rate_and_fractional_allowance():
    # 33,000 mt @ 8,000 mt/day = 4.125 days = 99h. Used 90h -> saved 9h = 0.375 d x 4,000 = 1,500.00.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("9000"), despatch_rate=D("4000"),
                                commencement_rule=CommencementRule.ON_NOR)
    p = port(dt(2026, 5, 4, 0), [work(dt(2026, 5, 4, 0), dt(2026, 5, 7, 18))], rate=8000, qty=33000)
    r = calculate([p], terms)
    assert r.allowed == H(99)
    assert r.used == H(90)
    assert r.despatch == D("1500.00")


# ---------------------------------------------------------------------------
# 5. Once on demurrage, always on demurrage
# ---------------------------------------------------------------------------


def _ood_case(once_on_demurrage: bool):
    # SSHEX (Sat 00:00 - Mon 00:00), allowed 24h, dem 20,000/day.
    # NOR Thu 05 Mar 08:00 + 6h -> Thu 14:00; laytime expires Fri 06 Mar 14:00.
    # Weather Sat 10:00-16:00; completed Mon 09 Mar 14:00.
    terms = LaytimeTerms.preset("SSHEX", demurrage_rate=D("20000"), once_on_demurrage=once_on_demurrage)
    events = [work(dt(2026, 3, 5, 14), dt(2026, 3, 9, 14)),
              SOFEvent(dt(2026, 3, 7, 10), dt(2026, 3, 7, 16), EventType.WEATHER)]
    return calculate([port(dt(2026, 3, 5, 8), events, hours=24)], terms)


def test_once_on_demurrage_always_on_demurrage():
    # Everything after Fri 14:00 counts, weekend and rain included:
    # Fri 14:00 -> Mon 14:00 = 72h = 3 days x 20,000 = USD 60,000.00.
    r = _ood_case(True)
    assert r.time_lost == H(72)
    assert r.demurrage == D("60000.00")
    weekend = [x for x in r.rows if dt(2026, 3, 7) <= x.start < dt(2026, 3, 9)]
    assert weekend and all(x.counted and x.on_demurrage for x in weekend)


def test_exceptions_continue_on_demurrage_when_flag_off():
    # Exceptions still apply: Sat+Sun (48h, rain inside it) excepted.
    # Demurrage = Fri 14:00-24:00 (10h) + Mon 00:00-14:00 (14h) = 24h = USD 20,000.00.
    r = _ood_case(False)
    assert r.time_lost == H(24)
    assert r.demurrage == D("20000.00")


def test_breakdown_stays_excepted_on_demurrage():
    # SHINC, allowed 10h, on NOR. Work 0-20h with a vessel breakdown 12-15h.
    # Laytime expires 10:00. Demurrage 10:00-20:00 minus 3h breakdown = 7h.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("24000"), commencement_rule=CommencementRule.ON_NOR)
    events = [work(dt(2026, 4, 7, 0), dt(2026, 4, 7, 20)),
              SOFEvent(dt(2026, 4, 7, 12), dt(2026, 4, 7, 15), EventType.BREAKDOWN, "Crane 3 broken")]
    r = calculate([port(dt(2026, 4, 7, 0), events, hours=10)], terms)
    assert r.time_lost == H(7)
    assert r.demurrage == D("7000.00")  # 7/24 x 24,000


# ---------------------------------------------------------------------------
# Reversible vs non-reversible
# ---------------------------------------------------------------------------


def _two_ports():
    # Load: allowed 48h. NOR Mon 01 Jun 08:00 +6h -> 14:00; completed Wed 03 Jun 02:00 = 36h used.
    # Disch: allowed 48h. NOR Wed 10 Jun 08:00 +6h -> 14:00; completed Sat 13 Jun 02:00 = 60h used.
    load = port(dt(2026, 6, 1, 8), [work(dt(2026, 6, 1, 14), dt(2026, 6, 3, 2))], hours=48, name="Load")
    disch = port(dt(2026, 6, 10, 8), [work(dt(2026, 6, 10, 14), dt(2026, 6, 13, 2))], hours=48,
                 name="Disch", op="discharge")
    return [load, disch]


def test_non_reversible_settles_each_port():
    # Load saved 12h x 5,000/24 = 2,500.00 despatch. Disch lost 12h x 10,000/24 = 5,000.00 demurrage.
    # Net 2,500.00 due to owners.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"))
    r = calculate(_two_ports(), terms)
    assert r.ports[0].settlement.despatch == D("2500.00")
    assert r.ports[1].settlement.demurrage == D("5000.00")
    assert (r.demurrage, r.despatch, r.balance) == (D("5000.00"), D("2500.00"), D("2500.00"))


def test_reversible_pools_allowance():
    # 96h allowed in total; 36h + 60h = 96h used -> no demurrage, no despatch.
    # At disport 60h remained, so laytime expires exactly at completion.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), reversible=True)
    r = calculate(_two_ports(), terms)
    assert r.allowed == H(96) and r.used == H(96)
    assert r.balance == D("0.00") and r.payable_to is None
    assert r.ports[1].allowed == H(60)
    assert r.rows[-1].running_total == H(96)


def test_reversible_arrives_on_demurrage_no_turn_time():
    # Pooled allowance = load 24h + disch 0h = 24h.
    # Load: NOR Mon 01 Jun 08:00 +6h -> 14:00, completed Wed 03 Jun 02:00 = 36h used -> 12h over.
    # Vessel arrives at disport already on demurrage, so no turn time: time counts from NOR.
    # Disch NOR Wed 10 Jun 08:00, work 10:00 -> Thu 11 Jun 08:00: 08:00 -> 08:00 = 24h on demurrage.
    # Total lost = 12h + 24h = 36h = 1.5 days x 10,000 = USD 15,000.00.
    load = port(dt(2026, 6, 1, 8), [work(dt(2026, 6, 1, 14), dt(2026, 6, 3, 2))], hours=24, name="Load")
    disch = port(dt(2026, 6, 10, 8), [work(dt(2026, 6, 10, 10), dt(2026, 6, 11, 8))], hours=0, name="Disch")
    r = calculate([load, disch], LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), reversible=True))
    assert r.ports[1].commencement == dt(2026, 6, 10, 8)
    assert r.ports[1].used == H(24)
    assert r.time_lost == H(36)
    assert r.demurrage == D("15000.00")


# ---------------------------------------------------------------------------
# Commencement rules and other details
# ---------------------------------------------------------------------------


def test_unless_sooner_commenced():
    # NOR 08:00 + 6h turn time = 14:00, but loading started 10:00 -> 10:00-14:00 counts.
    # Work 10:00 -> 22:00 = 12h used.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"))
    events = [work(dt(2026, 4, 7, 10), dt(2026, 4, 7, 22))]
    assert calculate([port(dt(2026, 4, 7, 8), events, hours=48)], terms).used == H(12)
    off = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), count_time_used_before_commencement=False)
    assert calculate([port(dt(2026, 4, 7, 8), events, hours=48)], off).used == H(8)


def test_gencon_noon_rule():
    terms = LaytimeTerms.preset("SHEX", demurrage_rate=D("10000"), commencement_rule=CommencementRule.GENCON_NOON)
    # NOR Thu 09:00 (before noon) -> 13:00 same day.
    p1 = port(dt(2026, 3, 5, 9), [work(dt(2026, 3, 5, 13), dt(2026, 3, 5, 20))], hours=48)
    assert calculate([p1], terms).ports[0].commencement == dt(2026, 3, 5, 13)
    # NOR Sat 15:00 (after noon) -> next working day 06:00; Sunday excepted -> Mon 09 Mar 06:00.
    p2 = port(dt(2026, 3, 7, 15), [work(dt(2026, 3, 9, 6), dt(2026, 3, 9, 20))], hours=48)
    assert calculate([p2], terms).ports[0].commencement == dt(2026, 3, 9, 6)


def test_port_holiday_excepted_under_shex_but_counts_under_shinc():
    # Wed 08 Apr 2026 declared a port holiday. ON_NOR Tue 00:00, work to Thu 00:00 = 48h clock.
    events = [work(dt(2026, 4, 7), dt(2026, 4, 9))]
    shex = LaytimeTerms.preset("SHEX", demurrage_rate=D("10000"), commencement_rule=CommencementRule.ON_NOR)
    shinc = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), commencement_rule=CommencementRule.ON_NOR)
    p = port(dt(2026, 4, 7), events, hours=72, holidays=(date(2026, 4, 8),))
    assert calculate([p], shex).used == H(24)
    assert calculate([p], shinc).used == H(48)


def test_holiday_sof_event_and_per_row_override():
    terms = LaytimeTerms.preset("SHEX", demurrage_rate=D("10000"), commencement_rule=CommencementRule.ON_NOR)
    events = [
        work(dt(2026, 4, 7, 0), dt(2026, 4, 7, 12)),
        SOFEvent(dt(2026, 4, 7, 12), dt(2026, 4, 7, 18), EventType.HOLIDAY, "Local holiday pm"),
        SOFEvent(dt(2026, 4, 7, 18), dt(2026, 4, 7, 20), EventType.SHIFTING, "Shifting - CP says counts", counts=True),
        SOFEvent(dt(2026, 4, 7, 20), dt(2026, 4, 7, 22), EventType.WORKING, "Charterers' stevedores' fault?", counts=False),
    ]
    # 12h + 0 (holiday) + 2h (shifting forced to count) + 0 (forced excepted) = 14h.
    assert calculate([port(dt(2026, 4, 7), events, hours=72)], terms).used == H(14)


def test_gaps_in_sof_count_as_laytime():
    # Laytime is running clock time: a gap with no SOF entry still counts.
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("10000"), commencement_rule=CommencementRule.ON_NOR)
    events = [work(dt(2026, 4, 7, 0), dt(2026, 4, 7, 4)), work(dt(2026, 4, 7, 6), dt(2026, 4, 7, 10))]
    r = calculate([port(dt(2026, 4, 7), events, hours=72)], terms)
    assert r.used == H(10)
    assert any(x.event_type is None and x.counted for x in r.rows)


def test_validation_errors():
    with pytest.raises(LaytimeError):
        SOFEvent(dt(2026, 1, 2), dt(2026, 1, 1))
    with pytest.raises(LaytimeError):
        AllowedLaytime()
    with pytest.raises(LaytimeError):
        calculate([], LaytimeTerms(demurrage_rate=D(1)))


def test_csv_export_and_formatting():
    terms = LaytimeTerms.preset("SHINC", demurrage_rate=D("20000"))
    p = port(dt(2026, 3, 2, 8), [work(dt(2026, 3, 2, 14), dt(2026, 3, 6, 2))], hours=72)
    text = result_to_csv(calculate([p], terms), title="MV Example")
    assert "MV Example" in text and "10000.00" in text and "due to Owners" in text
    assert format_duration(H(84)) == "3d 12h 00m"
    assert format_duration(timedelta(minutes=-90)) == "-0d 01h 30m"
