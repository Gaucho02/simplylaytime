"""Flask application factory for simplylaytime."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from laytime import format_days, format_dt, format_duration, format_hours, format_money

ROOT = Path(__file__).resolve().parent.parent


def create_app(config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"))
    if config:
        app.config.update(config)

    app.jinja_env.filters.update(
        duration=format_duration, days=format_days, hours=format_hours, dt=format_dt, money=format_money,
    )

    from .routes import bp

    app.register_blueprint(bp)
    return app
