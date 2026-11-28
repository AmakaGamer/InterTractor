"""HTTP API for the Rodi Vision app (slot C)."""

from __future__ import annotations

from rodi.api.app import create_app

app = create_app()

__all__ = ["app", "create_app"]
