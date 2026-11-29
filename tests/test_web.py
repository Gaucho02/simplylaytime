"""Smoke tests for the Flask UI: form -> results -> CSV."""

import json

import pytest

from app import create_app
from app.forms import example_state


@pytest.fixture()
def client():
    return create_app({"TESTING": True}).test_client()


def _form(**overrides):
    data = {
        "reference": "MV Test", "currency": "USD", "demurrage_rate": "20,000", "despatch_rate": "",
        "terms_preset": "SHINC", "commencement_rule": "turn_time", "turn_time_hours": "6",
        "once_on_demurrage": "on", "count_before_commencement": "on",
        "excepted_types": ["weather", "shifting", "breakdown"],
        "port-0-name": "Santos", "port-0-operation": "load", "port-0-nor": "2026-03-02T08:00",
        "port-0-completed": "", "port-0-allowed_mode": "hours", "port-0-allowed_hours": "72",
        "port-0-ev_start": ["2026-03-02T14:00"], "port-0-ev_end": ["2026-03-06T02:00"],
        "port-0-ev_type": ["working"], "port-0-ev_remark": ["Loading"],
    }
    data.update(overrides)
    return data


def test_index_and_example_render(client):
    assert b"Laytime calculation" in client.get("/").data
    page = client.get("/?example=1").data
    assert b"Rosario" in page and b"Rain, hatches closed" in page


def test_calculate_shows_timesheet_and_summary(client):
    r = client.post("/calculate", data=_form())
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    # Same numbers as the SHINC worked example: 84h used, 12h lost, USD 10,000.
    assert "Demurrage due to owners" in html
    assert "USD 10,000.00" in html
    assert "3d 12h 00m" in html


def test_validation_errors_rerender_form(client):
    r = client.post("/calculate", data=_form(**{"demurrage_rate": "", "port-0-nor": "garbage"}))
    assert r.status_code == 400
    html = r.get_data(as_text=True)
    assert "Demurrage rate is required" in html and "not a valid date/time" in html
    assert 'value="MV Test"' in html  # inputs preserved


def test_csv_export_and_edit_roundtrip(client):
    state = example_state()
    r = client.post("/export.csv", data={"state_json": json.dumps(state)})
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert "attachment" in r.headers["Content-Disposition"]
    assert "Rosario" in r.get_data(as_text=True)
    e = client.post("/edit", data={"state_json": json.dumps(state)})
    assert b"Rosario" in e.data


def test_example_calculates(client):
    r = client.post("/calculate", data={"state_json": json.dumps(example_state())})
    assert r.status_code == 200
    assert b"Laytime statement" in r.data
