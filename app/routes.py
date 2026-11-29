"""HTTP routes: the input form, the results page and CSV export."""

from __future__ import annotations

import json
import re

from flask import Blueprint, Response, render_template, request

from laytime import EVENT_LABELS, CommencementRule, EventType, LaytimeError, calculate, result_to_csv

from .forms import (
    PRESETS, TOGGLEABLE_TYPES, WEEKDAYS, FormErrors, build_inputs, default_state, empty_port,
    example_state, state_from_form,
)

bp = Blueprint("main", __name__)


def _render_form(state, errors=None, status=200):
    return render_template(
        "index.html",
        state=state,
        errors=errors or [],
        presets=PRESETS,
        weekdays=WEEKDAYS,
        event_types=list(EventType),
        event_labels=EVENT_LABELS,
        toggleable_types=TOGGLEABLE_TYPES,
        rules=list(CommencementRule),
        blank_port=empty_port("discharge"),
    ), status


def _state_from_request():
    """Either the posted form fields or a JSON state round-tripped from results."""
    raw = request.form.get("state_json")
    if raw:
        try:
            state = json.loads(raw)
            if isinstance(state, dict):
                return state
        except ValueError:
            pass
    return state_from_form(request.form)


def _compute(state):
    ports, terms = build_inputs(state)
    try:
        return calculate(ports, terms)
    except LaytimeError as exc:
        raise FormErrors([str(exc)]) from exc


@bp.get("/")
def index():
    state = example_state() if request.args.get("example") else default_state()
    return _render_form(state)


@bp.post("/edit")
def edit():
    return _render_form(_state_from_request())


@bp.post("/calculate")
def calculate_view():
    state = _state_from_request()
    try:
        result = _compute(state)
    except FormErrors as exc:
        return _render_form(state, exc.errors, status=400)
    return render_template("result.html", result=result, state=state, state_json=json.dumps(state))


@bp.post("/export.csv")
def export_csv():
    state = _state_from_request()
    try:
        result = _compute(state)
    except FormErrors as exc:
        return Response("\n".join(exc.errors), status=400, mimetype="text/plain")
    ref = state.get("reference", "")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ref).strip("-")[:60] or "laytime"
    return Response(
        result_to_csv(result, title=ref),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{slug}.csv"'},
    )


@bp.get("/healthz")
def healthz():
    return {"status": "ok"}
