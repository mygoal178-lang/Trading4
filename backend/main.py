"""Vercel / local entrypoint re-export.

Vercel Services entrypoint can be either:
  - app.main:app  (package path)
  - main:app      (this file)
"""
from app.main import app

__all__ = ["app"]
