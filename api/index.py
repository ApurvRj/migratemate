"""Vercel serverless entrypoint exporting the FastAPI application."""

from app.api import app

__all__ = ["app"]
