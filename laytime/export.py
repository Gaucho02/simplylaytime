"""CSV export of a laytime result (standard library only)."""

from __future__ import annotations

import csv
import io

from .formatting import format_days, format_duration, format_hours
from .models import VoyageResult


def result_to_csv(result: VoyageResult, title: str = "") -> str:
    """Render the time-sheet and summary as CSV text."""
    t = result.terms
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["simplylaytime - laytime statement"])
    if title:
        w.writerow([title])
    w.writerow(["Terms", t.terms_label, "Laytime", "Reversible" if t.reversible else "Non-reversible"])
    w.writerow(["Demurrage rate / day", f"{t.demurrage_rate:.2f}", "Despatch rate / day", f"{t.effective_despatch_rate:.2f}", "Currency", t.currency])
    w.writerow([])
    w.writerow(["Port", "From", "To", "Duration (d h m)", "Duration (hours)", "Event", "Remark",
                "Counted", "Note", "Time counted (hours)", "Running total (d h m)", "Running total (days)"])
    for r in result.rows:
        w.writerow([
            r.port, r.start.strftime("%Y-%m-%d %H:%M"), r.end.strftime("%Y-%m-%d %H:%M"),
            format_duration(r.duration), format_hours(r.duration), r.description, r.remark,
            "Yes" if r.counted else "No", r.note, format_hours(r.time_counted),
            format_duration(r.running_total), format_days(r.running_total),
        ])
    w.writerow([])
    w.writerow(["Port", "Commenced", "Completed", "Allowed (d h m)", "Used (d h m)", "Demurrage", "Despatch"])
    for p in result.ports:
        s = p.settlement
        w.writerow([
            p.port.name, p.commencement.strftime("%Y-%m-%d %H:%M"), p.completion.strftime("%Y-%m-%d %H:%M"),
            format_duration(p.allowed), format_duration(p.used),
            f"{s.demurrage:.2f}" if s else "", f"{s.despatch:.2f}" if s else "",
        ])
    w.writerow([])
    w.writerow(["Summary", "d h m", "days"])
    w.writerow(["Laytime allowed", format_duration(result.allowed), format_days(result.allowed)])
    w.writerow(["Laytime used", format_duration(result.used), format_days(result.used)])
    w.writerow(["Time saved", format_duration(result.time_saved), format_days(result.time_saved)])
    w.writerow(["Time lost (on demurrage)", format_duration(result.time_lost), format_days(result.time_lost)])
    w.writerow(["Demurrage", f"{result.demurrage:.2f}"])
    w.writerow(["Despatch", f"{result.despatch:.2f}"])
    w.writerow(["Balance", f"{abs(result.balance):.2f}", f"due to {result.payable_to}" if result.payable_to else "nil"])
    return buf.getvalue()
