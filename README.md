# simplylaytime

Laytime & demurrage calculator for shipbrokers: the post-fixture sister product to
[simplybroking](https://www.simplybroking.com).

Enter the charter party terms and the statement of facts (SOF). simplylaytime works out
when laytime commenced and when it expired, then produces a time-sheet showing each period
as counted or excepted with a running total. It reports laytime used against laytime
allowed and the demurrage or despatch due. You can download the result as CSV.

## Features

- **Allowed laytime** as fixed hours or as a load/discharge rate × cargo quantity.
- **Demurrage / despatch** rates per day; despatch defaults to half demurrage. Money is
  calculated with `decimal.Decimal`, pro rata to the second and rounded half-up to cents.
- **Commencement**: NOR + turn time (e.g. 6h), the GENCON rule (NOR by 12:00 → 13:00; after
  12:00 → 06:00 next working day), or on NOR. "Unless sooner commenced" is optional.
- **Calendar terms**: SHINC, SHEX, SSHEX, or a custom weekly excepted window such as
  Saturday 12:00 – Monday 08:00, plus port holidays. "Unless used" is optional.
- **SOF event types**: working, waiting, weather, shifting, holiday, breakdown, strike, and
  "other" (counts or excepted). You choose which types are excepted.
- **Once on demurrage, always on demurrage**, with vessel breakdown optionally still excepted.
- **Reversible or non-reversible** laytime across several load/discharge ports.
- Time-sheet, summary, CSV export and a print-friendly results page.

## Project layout

```
laytime/        Pure-Python calculation engine (no Flask imports)
  models.py     Dataclasses: terms, port calls, SOF events, results
  calendar.py   Excepted calendar (weekend windows, holidays)
  engine.py     The calculation: calculate(ports, terms) -> VoyageResult
  formatting.py Duration / money formatting helpers
  export.py     CSV export
app/            Flask app factory, routes, form parsing
templates/      Jinja templates (server-rendered)
static/         CSS and a small vanilla-JS helper for the form
tests/          pytest: worked engine examples + web smoke tests
wsgi.py         WSGI entry point (PythonAnywhere / gunicorn)
```

## Setup and run

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt

pytest                              # run the tests
flask --app wsgi run --debug        # http://127.0.0.1:5000
```

Click **Load example** in the header to fill the form with a worked SHEX load-port case.

### Using the engine directly

```python
from datetime import datetime
from decimal import Decimal
from laytime import AllowedLaytime, EventType, LaytimeTerms, PortCall, SOFEvent, calculate

terms = LaytimeTerms.preset("SHEX", demurrage_rate=Decimal("15000"))
port = PortCall(
    name="Santos",
    nor_tendered=datetime(2026, 3, 6, 10, 0),
    allowed=AllowedLaytime(rate_per_day=Decimal("10000"), quantity=Decimal("50000")),
    events=(SOFEvent(datetime(2026, 3, 6, 16), datetime(2026, 3, 12, 4), EventType.WORKING),),
)
result = calculate([port], terms)
print(result.used, result.demurrage, result.despatch, result.payable_to)
```

### Deploying on PythonAnywhere

1. Clone the repo, create a virtualenv and `pip install -r requirements.txt`.
2. Web tab → *Add a new web app* → *Manual configuration* (choose your Python version).
3. Set the virtualenv path. In the WSGI configuration file, add the project directory to
   `sys.path` and use `from wsgi import application`.
4. Map `/static/` to the repo's `static/` folder, set a `SECRET_KEY` environment variable,
   and reload.

The app is stateless: nothing is stored on the server. "Edit inputs" and "Download CSV" re-post
the inputs.

## How the calculation works

The period from NOR (or the first SOF entry, if earlier) to completion is cut at every
boundary that could change the treatment: SOF period edges, excepted calendar windows,
laytime commencement and the exact moment laytime expires. Each slice is then classified:

1. **Before commencement**: not counted, unless cargo was being worked and "unless sooner
   commenced" is on.
2. **On demurrage** with "once on demurrage" on: counts, except types still excepted on
   demurrage (default: vessel breakdown).
3. Otherwise an **excepted SOF type** does not count. An **excepted calendar period** does
   not count either, unless "unless used" is on and cargo was being worked. Everything else
   counts.

Adjacent slices with the same treatment are merged into one time-sheet line.

## Assumptions

Where laytime practice varies, the defaults follow the most common English-law and market
interpretation. All of them can be changed in the form or in `LaytimeTerms`.

- **Times are port local time** (naive datetimes). There is no time-zone conversion between
  ports.
- **SHEX** excepts the whole calendar Sunday (00:00–24:00) plus holidays. **SSHEX** excepts
  Saturday 00:00 to Monday 00:00 plus holidays. Charter parties that define the weekend
  differently (e.g. Saturday 12:00 to Monday 08:00) should use the **Custom** window.
- **SHEX means excepted even if used.** Time worked during an excepted period counts only
  when "unless used" (SHEXUU) is ticked. With UU, only the time actually worked counts, not
  the whole excepted period.
- **Holidays** (port holiday dates and SOF rows of type Holiday) are excepted under
  SHEX/SSHEX/Custom and count under SHINC.
- **Gaps in the SOF count.** Laytime is clock time, so any time between commencement and
  completion that no SOF row covers counts as laytime.
- **Overlapping SOF rows**: an excepted period (e.g. rain) takes precedence over a counting
  one (e.g. working). Between excepted types, breakdown > weather > strike > shifting > other.
- **Default excepted types**: weather, shifting, breakdown, strike and "other – excepted".
  Waiting for berth after NOR + turn time counts. Turn time is clock time and is not
  interrupted by weekends or holidays.
- **Once on demurrage, always on demurrage** is on by default. Weather, weekends, holidays,
  shifting and strikes all count once laytime has expired. Vessel breakdown (owners' fault)
  stays excepted.
- **Unless sooner commenced** is on by default: cargo work before commencement counts, still
  subject to calendar exceptions.
- **GENCON rule**: NOR up to and including 12:00 → 13:00 the same day. Otherwise 06:00 on the
  next day that is not an excepted day.
- **Reversible laytime** pools the allowance across all ports and carries the time used
  forward. A vessel that arrives at a later port already on demurrage gets no turn time:
  demurrage runs from NOR tendered.
- **Non-reversible laytime** settles each port separately (demurrage or despatch per port), and
  the voyage totals are the sums. Averaging is not supported yet.
- **Despatch** is paid on laytime saved (equivalent to "working time saved"). "All time
  saved" is not supported yet.
- **Rounding**: allowances from rate × quantity are rounded to the nearest second. Amounts
  are pro rata and rounded half-up to 2 decimal places. The UI shows durations to the
  nearest minute.

## Next steps

- **SOF import**: parse PDF/Excel statements of facts (e.g. with `pdfplumber`/`openpyxl`)
  into SOF rows for the user to review.
- **PDF claim export**: a formatted laytime statement or demurrage claim on letterhead.
- **User accounts and saved calculations**, so a broker can keep claims per fixture and link
  them to simplybroking fixtures.
- **More CP terms**: averaging, "all time saved" despatch, half-rate demurrage for weather,
  WIBON/WIPON/WCCON, time-zone aware ports, NOR validity checks, and laytime clauses from
  standard forms (GENCON, ASBATANKVOY, NYPE).
- **Deploy to PythonAnywhere** alongside simplybroking. Add CSRF protection
  (Flask-WTF) once there are accounts.
