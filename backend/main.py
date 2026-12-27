"""Uvicorn entry point for the LeadScope FastAPI backend."""

import uvicorn

from backend.app.api.app import app

__all__ = ["app"]

if __name__ == "__main__":
    uvicorn.run("backend.app.api.app:app", host="127.0.0.1", port=8000, reload=True)
