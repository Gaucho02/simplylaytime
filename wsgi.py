"""WSGI entry point (PythonAnywhere: point the WSGI config file at this)."""

from app import create_app

application = create_app()
app = application
